"""Optional sources on the network. A separate small service asks them, and writes data files.

The display itself never uses the network. Without an enabled source, the service is not
installed and nothing here runs."""

import http.client
import ipaddress
import json
import re
import signal
import socket
import ssl
import time
from urllib.parse import quote, urlsplit

from . import devices, feeds, onboard, service, vault

LIMIT = 256 * 1024
PATIENCE = 20  # Seconds for one source, whatever it does
SOURCES = 8
ITEMS = 16
UNIT = "scry88-data.service"
SLOWEST = 3600
# Shortest and usual seconds between questions, whether it needs a key, and what it is.
KINDS = {
    "weather": ("Weather", 900, 1800, False),
    "home": ("Home Assistant", 10, 30, True),
    "printer": ("3D printer (OctoPrint)", 10, 15, True),
    "ups": ("UPS (Network UPS Tools)", 5, 15, False),
    "server": ("Server check", 30, 60, False),
}
WEATHER = "https://api.open-meteo.com"
ENTITY = r"[a-z0-9_]{1,40}\.[a-z0-9_]{1,100}"
SKY = (
    ((0,), "Clear"), ((1, 2), "Partly cloudy"), ((3,), "Cloudy"), ((45, 48), "Fog"), (range(51, 58), "Drizzle"),
    (range(61, 68), "Rain"), (range(71, 78), "Snow"), (range(80, 83), "Showers"), ((85, 86), "Snow showers"), (range(95, 100), "Thunderstorm"),
)


class Refused(ValueError):
    """The key is wrong or was withdrawn. Asking again soon would not help."""


def path():
    return devices.config() / "scry88/sources.json"


def status_path():
    return service.folder() / "sources.json"


def address(text, schemes=("http", "https")):
    """A plain address: no user name, question mark or fragment."""
    text = text.strip().rstrip("/") if isinstance(text, str) else ""
    try:
        parts = urlsplit(text)
        parts.port
    except ValueError as exc:
        raise ValueError("Enter a complete address, such as https://192.168.1.10:8123") from exc
    if len(text) > 200 or not text.isascii() or not text.isprintable() or " " in text or parts.scheme not in schemes or not parts.hostname:
        raise ValueError("Enter a complete address, such as https://192.168.1.10:8123")
    if parts.username is not None or parts.password is not None or parts.query or parts.fragment or "?" in text or "#" in text:
        raise ValueError("Leave names, passwords, ? and # out of the address")
    return text


def check(source):
    """One source as it is stored. Nothing in it is secret."""
    keys = {"id", "kind", "address", "interval", "items", "enabled"}
    if not isinstance(source, dict) or set(source) != keys or source["kind"] not in KINDS:
        raise ValueError("Invalid source")
    kind = source["kind"]
    if not isinstance(source["id"], str) or not re.fullmatch(kind + r"(?:-[2-9])?", source["id"]) or type(source["enabled"]) is not bool:
        raise ValueError("Invalid source")
    if type(source["interval"]) is not int or not KINDS[kind][1] <= source["interval"] <= 86400:
        raise ValueError(f"Ask at most every {KINDS[kind][1]} seconds")
    items = source["items"]
    if not isinstance(items, list) or len(items) > ITEMS:
        raise ValueError(f"Use at most {ITEMS} entries")
    if kind == "weather":
        ok = len(items) == 2 and all(type(v) in (int, float) and abs(v) <= 180 and round(v, 1) == v for v in items)
        if not ok or abs(items[0]) > 90 or source["address"] != WEATHER:
            raise ValueError("Choose a rough location, with one decimal")
    elif kind == "home":
        if not items or not all(isinstance(v, str) and re.fullmatch(ENTITY, v) for v in items) or len(set(items)) != len(items):
            raise ValueError("Enter entity names such as sensor.kitchen_temperature, one per line")
    elif kind == "ups":
        if len(items) != 1 or not isinstance(items[0], str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", items[0]):
            raise ValueError("Enter the name of the UPS, such as ups")
    elif items:
        raise ValueError("Invalid source")
    if kind != "weather":
        address(source["address"], ("nut",) if kind == "ups" else ("http", "https"))
    return source


def read():
    """Everything in the file, checked only on the outside."""
    with path().open("rb") as f:
        data = json.loads(f.read(32768))
    if data["version"] != 1 or not isinstance(data["sources"], list):
        raise ValueError("Unknown sources file")
    return data["sources"]


def strict():
    found = read()
    if len(found) > SOURCES or len({check(s)["id"] for s in found}) != len(found):
        raise ValueError("Unknown sources file")


def load():
    try:
        found = read()[:SOURCES]
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return []
    good = []
    for source in found:
        try:
            if check(source)["id"] not in {s["id"] for s in good}:
                good.append(source)
        except (ValueError, TypeError):
            continue
    return good


def save(sources):
    if len(sources) > SOURCES:
        raise ValueError(f"Use at most {SOURCES} sources")
    for source in sources:
        check(source)
    devices.set_aside(path(), strict)
    devices.save(path(), json.dumps({"version": 1, "sources": sources}))


def private(ip):
    ip = ipaddress.ip_address(ip.partition("%")[0])
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return ip.is_loopback or ip.is_private or ip.is_link_local


def nearby(sock):
    """Without encryption, only talk to this computer or the home network."""
    if not private(sock.getpeername()[0]):
        raise ValueError("Use an https address outside your home network")


def fetch(base, target, headers=None, limit=LIMIT):
    """One question. Follows no redirect, uses no proxy or cookie. Return (status, body)."""
    parts = urlsplit(base)
    if parts.scheme == "https":
        line = http.client.HTTPSConnection(parts.hostname, parts.port, timeout=8, context=ssl.create_default_context())
    else:
        line = http.client.HTTPConnection(parts.hostname, parts.port, timeout=8)
    try:
        line.connect()
        if parts.scheme != "https":
            nearby(line.sock)
        # Checked before anything, such as the key, is sent.
        line.request("GET", parts.path + target or "/", headers={"User-Agent": "Scry88", "Accept": "application/json", **(headers or {})})
        answer = line.getresponse()
        if not limit:
            return answer.status, b""
        body = bytearray()
        while part := answer.read1(16384):
            body += part
            if len(body) > limit:
                raise ValueError("The answer is too large")
        return answer.status, bytes(body)
    finally:
        line.close()


def ask(base, target, headers=None):
    status, body = fetch(base, target, headers)
    if status in (401, 403):
        raise Refused("The key was refused")
    if status != 200:
        raise ValueError(f"The server answered with error {status}")
    try:
        data = json.loads(body)
    except (ValueError, RecursionError) as exc:
        raise ValueError("The answer cannot be read") from exc
    if not isinstance(data, dict):
        raise ValueError("The answer cannot be read")
    return data


def plain(value, longest):
    text = "".join(c for c in str(value) if c.isprintable()).strip()
    return text[:longest]


def number(value):
    if type(value) not in (int, float) or not feeds.finite(value):
        raise ValueError("The answer cannot be read")
    return value


def weather(source, key):
    from . import units

    warm = units.load()["fahrenheit"]
    lat, lon = source["items"]
    data = ask(source["address"], f"/v1/forecast?latitude={lat:.1f}&longitude={lon:.1f}"
        "&current=temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m"
        "&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max&forecast_days=1&timezone=auto"
        + ("&temperature_unit=fahrenheit&wind_speed_unit=mph" if warm else ""))
    degree, speed = ("°F", "mph") if warm else ("°C", "km/h")
    now, day = data["current"], data["daily"]
    code = number(now["weather_code"])
    found = [("temperature", "Temperature", round(number(now["temperature_2m"])), degree)]
    found.append(("sky", "Sky", next((words for codes, words in SKY if code in codes), "Unknown"), ""))
    found.append(("humidity", "Humidity", number(now["relative_humidity_2m"]), "%"))
    found.append(("wind", "Wind", round(number(now["wind_speed_10m"])), speed))
    found.append(("high", "High today", round(number(day["temperature_2m_max"][0])), degree))
    found.append(("low", "Low today", round(number(day["temperature_2m_min"][0])), degree))
    if day["precipitation_probability_max"][0] is not None:
        found.append(("rain", "Chance of rain", number(day["precipitation_probability_max"][0]), "%"))
    return {"values": [dict(id=i, name=n, value=v, unit=u) for i, n, v, u in found]}


def home(source, key):
    rows, used = [], set()
    for entity in source["items"]:
        name = re.sub("[^a-z0-9_-]", "-", entity.partition(".")[2]).strip("-_")[:29] or "value"
        while name in used:
            name = f"{name[:29]}-{len(used)}"
        used.add(name)
        row = {"id": name, "name": plain(entity, 60)}
        rows.append(row)
        try:
            data = ask(source["address"], "/api/states/" + quote(entity, safe="."), {"Authorization": "Bearer " + key})
        except Refused:
            raise
        except ValueError:
            row["error"] = "Not found"
            continue
        about = data.get("attributes")
        about = about if isinstance(about, dict) else {}
        row["name"] = plain(about.get("friendly_name", ""), 60) or row["name"]
        state = data.get("state")
        if not isinstance(state, str) or state in ("unavailable", "unknown"):
            row["error"] = "Unavailable"
            continue
        try:
            row["value"] = number(float(state))
            row["unit"] = plain(about.get("unit_of_measurement") or "", 8)
        except ValueError:
            row["value"] = plain(state, 80)
    return {"values": rows}


def printer(source, key):
    data = ask(source["address"], "/api/job", {"X-Api-Key": key})
    state = plain(data.get("state", ""), 60)
    progress = data.get("progress") if isinstance(data.get("progress"), dict) else {}
    job = data.get("job") if isinstance(data.get("job"), dict) else {}
    file = job.get("file") if isinstance(job.get("file"), dict) else {}
    done, left = progress.get("completion"), progress.get("printTimeLeft")
    done = min(100, max(0, done)) if type(done) in (int, float) and abs(done) < 1e15 else None
    word = state.lower()
    row = {"id": "print", "name": plain(file.get("name") or "", 60) or "Print"}
    if word.startswith(("printing", "finishing", "starting")):
        row["state"] = "running"
        if type(left) in (int, float) and 0 <= left < 1e8:
            row["ends"] = time.time() + left
    elif word.startswith(("paus", "resum")):
        row |= {"state": "waiting", "detail": state}
    elif word.startswith("cancel"):
        row["state"] = "cancelled"
    elif word.startswith(("error", "offline")):
        row |= {"state": "failed", "detail": state[:80]}
    elif done == 100:
        row["state"] = "done"
    else:
        return {"jobs": []}
    if done is not None:
        row["progress"] = done
    return {"jobs": [row]}


def ups(source, key):
    parts = urlsplit(source["address"])
    name, found = source["items"][0], {}
    with socket.create_connection((parts.hostname, parts.port or 3493), timeout=8) as line:
        nearby(line)
        with line.makefile("rb") as f:
            for var in ("ups.status", "battery.charge", "battery.runtime", "ups.load"):
                line.sendall(f"GET VAR {name} {var}\n".encode())
                text = f.readline(1024).decode("ascii", "replace")
                if match := re.match(rf'VAR {name} {re.escape(var)} "([^"]*)"\r?\n', text):
                    found[var] = match[1]
                elif "UNKNOWN-UPS" in text:
                    raise ValueError("No UPS with this name")
                elif "ACCESS-DENIED" in text:
                    raise Refused("Access denied")
                elif not text.startswith("ERR"):
                    raise ValueError("The answer cannot be read")
    flags = found.get("ups.status", "").split()
    words = "Battery low" if "LB" in flags else "On battery" if "OB" in flags else "Online" if "OL" in flags else "Unknown"
    rows = [{"id": "status", "name": "Status", "value": words}]
    for var, key, title, unit, part in (("battery.charge", "charge", "Charge", "%", 1), ("battery.runtime", "left", "Time left", "min", 60), ("ups.load", "load", "Load", "%", 1)):
        try:
            rows.append({"id": key, "name": title, "value": round(number(float(found[var])) / part), "unit": unit})
        except (KeyError, ValueError):
            continue
    return {"values": rows}


def server(source, key):
    start = time.monotonic()
    try:
        status, _ = fetch(source["address"], "", limit=0)
        words = "Up" if status < 400 else f"Error {status}"
    except ssl.SSLError:
        words = "Bad certificate"
    except (OSError, http.client.HTTPException):
        words = "Down"
    rows = [{"id": "status", "name": "Status", "value": words}]
    if words == "Up":
        rows.append({"id": "answer", "name": "Answer time", "value": round((time.monotonic() - start) * 1000), "unit": "ms"})
    return {"values": rows}


ASK = {"weather": weather, "home": home, "printer": printer, "ups": ups, "server": server}


def title(source):
    return KINDS[source["kind"]][0].partition(" (")[0] + source["id"][len(source["kind"]):].replace("-", " ")


def explain(source):
    """What will go out, in plain words. Shown before a source is turned on."""
    sent = {
        "weather": "the rough location {0}, {1}", "home": "your access token and the entity names you listed",
        "printer": "your API key", "ups": "the name of the UPS", "server": "nothing but the request",
    }[source["kind"]].format(*(source["items"] if source["kind"] == "weather" else ()))
    every = source["interval"]
    pace = f"{every // 60} minutes" if every >= 120 else f"{every} seconds"
    return f"Contacts {source['address']} every {pace} and sends {sent}."


def once(source, key):
    """Ask one source and check its answer as strictly as any other program's data."""
    if KINDS[source["kind"]][3] and (not key or not key.isascii() or not key.isprintable()):
        raise Refused("Enter its key again")

    def stop(*_):
        raise TimeoutError("No answer in time")

    before = signal.signal(signal.SIGALRM, stop)
    signal.setitimer(signal.ITIMER_REAL, PATIENCE)
    try:
        data = ASK[source["kind"]](source, key)
    except (KeyError, IndexError, TypeError, AttributeError, ArithmeticError, RecursionError) as exc:
        raise ValueError("The answer cannot be read") from exc
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)
    data = {"name": title(source), "expires": max(60, 3 * source["interval"]), **data}
    feeds.check({"format": "scry88-data", "version": 1, "producer": source["id"], "sent": time.time(), **data}, source["id"])
    return data


def problem(exc):
    """Words for a failure. Never the address, answer or key."""
    if isinstance(exc, ssl.SSLCertVerificationError):
        return "Its certificate cannot be verified"
    if isinstance(exc, TimeoutError):
        return "No answer in time"
    if isinstance(exc, (OSError, http.client.HTTPException)):
        return "No connection"
    return str(exc)[:120]


def key_for(source):
    if not KINDS[source["kind"]][3]:
        return ""
    with vault.Vault() as store:
        return store.get(source["id"], source["address"])


class Collector:
    def __init__(self, sources):
        self.sources = [s for s in sources if s["enabled"]]
        self.due = {s["id"]: 0 for s in self.sources}
        self.failed = {s["id"]: 0 for s in self.sources}
        self.keys = {}
        self.said = {}

    def step(self, now):
        """Ask whatever is due. Return the seconds until the next question."""
        for source in self.sources:
            id = source["id"]
            if self.due[id] > now:
                continue
            wait = source["interval"]
            try:
                if id not in self.keys:
                    self.keys[id] = key_for(source)
                feeds.write(id, once(source, self.keys[id]))
                self.failed[id] = 0
                self.said[id] = {"when": time.time(), "problem": ""}
            except (OSError, ValueError, http.client.HTTPException) as exc:
                words = problem(exc)
                self.keys.pop(id, None)
                self.failed[id] += 1
                self.said[id] = {"when": time.time(), "problem": words}
                wait = max(wait, SLOWEST) if isinstance(exc, Refused) else max(wait, min(SLOWEST, wait * 2 ** min(self.failed[id], 12)))
                if isinstance(exc, vault.Unavailable):
                    # Usually right after login, before the password store is open.
                    wait = 60
                if isinstance(exc, Refused):
                    # An outage keeps the last answer until it expires. This will not mend itself.
                    feeds.write(id, {"name": title(source), "expires": 86400, "error": words})
            self.due[id] = now + wait
        try:
            devices.save(status_path(), json.dumps(self.said))
        except OSError:
            pass
        return max(1, min(self.due.values()) - now) if self.due else None


def run():
    """The service. Ends by itself when no source is on."""
    def leave(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, leave)
    collector = Collector(load())
    try:
        while (wait := collector.step(time.monotonic())) is not None:
            time.sleep(wait)
    except KeyboardInterrupt:
        pass
    return 0


def attempt(text):
    """For the Test button: a source and its key come on standard input, never as arguments."""
    try:
        data = json.loads(text)
        source = check(data["source"])
        answer = once(source, data["key"] or key_for(source))
        print(json.dumps({"data": answer}))
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException) as exc:
        print(json.dumps({"problem": problem(exc)}))
    return 0


def states():
    try:
        data = json.loads(status_path().read_text())
        return {k: v for k, v in data.items() if isinstance(v, dict) and type(v.get("when")) in (int, float) and isinstance(v.get("problem"), str)}
    except (OSError, ValueError, KeyError, AttributeError):
        return {}


# The service of its own. Written only while a source is on.


def unit():
    return devices.config() / "systemd/user" / UNIT


def apply(launcher=None):
    """Match the service to the sources that are on: install and restart it, or remove it."""
    dest = unit()
    if dest.is_symlink() or (dest.exists() and onboard.MARKER not in dest.read_text()):
        raise ValueError(f"{dest} was not created by Scry88. Rename or remove it, then try again.")
    sources = load()
    if any(s["enabled"] for s in sources):
        if not onboard.available():
            raise ValueError("Online sources need systemd.")
        devices.save(dest, onboard.unit_text(launcher or devices.LAUNCH, UNIT))
        onboard.control("daemon-reload")
        onboard.control("enable", UNIT)
        onboard.control("restart", UNIT)
    elif dest.exists():
        onboard.control("disable", "--now", UNIT)
        dest.unlink()
        onboard.control("daemon-reload")
        try:
            status_path().unlink(missing_ok=True)
        except (OSError, ValueError, KeyError):
            pass


def outdated(launcher=None):
    """Whether the service still starts another copy of Scry88, such as an older version."""
    dest = unit()
    try:
        return onboard.MARKER in (text := dest.read_text()) and text != onboard.unit_text(launcher or devices.LAUNCH, UNIT)
    except (OSError, ValueError):
        return False
