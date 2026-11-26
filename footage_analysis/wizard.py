from .config import new_profile, safe_name, save_profile
from .detector import CLASS_GROUPS
from .schedule import format_days, parse_clock, parse_days
from .zone_editor import ZoneEditor, edit_zones_text
from .zones import DETECT, IGNORE

GROUPS = list(CLASS_GROUPS)
TAMPER_QUESTIONS = [
    ("covered", "Alert when the camera is covered or blinded?"),
    ("moved", "Alert when the camera is moved or turned?"),
]
OFFLINE_QUESTION = ("offline", "Alert when the camera goes offline?")


def ask(prompt):
    try:
        return input(prompt)
    except EOFError:
        raise SystemExit("\nInput closed, setup aborted.")


def ask_yes(prompt, default=True):
    while True:
        answer = ask(f"{prompt} [{'Y/n' if default else 'y/N'}]: ").strip().lower()
        if not answer:
            return default
        if answer in ("y", "yes", "n", "no"):
            return answer.startswith("y")


def ask_groups(prompt, default):
    options = "  ".join(f"{index}) {group}" for index, group in enumerate(GROUPS, start=1))
    default_text = ",".join(str(GROUPS.index(group) + 1) for group in default)
    while True:
        answer = ask(f"{prompt}\n  {options}\n  Choose numbers, e.g. 1,2 [{default_text}]: ").strip()
        if not answer:
            return list(default)
        try:
            picked = sorted({int(part) for part in answer.replace(" ", "").split(",")})
            if picked and all(1 <= number <= len(GROUPS) for number in picked):
                return [GROUPS[number - 1] for number in picked]
        except ValueError:
            pass
        print(f"  Enter numbers between 1 and {len(GROUPS)}.")


def ask_zone_names(zones):
    used = set()
    detect_count = ignore_count = 0
    for zone in zones:
        if zone["kind"] == IGNORE:
            ignore_count += 1
            zone["name"] = f"Ignore {ignore_count}"
            continue
        detect_count += 1
        default = f"Zone {detect_count}"
        while True:
            name = ask(f"Name for detection zone {detect_count} [{default}]: ").strip() or default
            if name.lower() not in used:
                used.add(name.lower())
                zone["name"] = name
                break
            print("  That name is already used.")
    return zones


def ask_zones(frame, navigate, reference_path, display):
    print("\nStep: draw the zones (detection = breach if a chosen object stands in it, ignore = never alert).")
    while True:
        if display:
            zones = ZoneEditor(frame, [], navigate).run()
            if zones is None:
                raise SystemExit("Setup cancelled.")
        else:
            zones = edit_zones_text(frame, reference_path, ask)
        if any(zone["kind"] == DETECT for zone in zones):
            return ask_zone_names(zones)
        print("  At least one detection zone is required.")


def ask_ignore_times(zone_names):
    print("\nStep: ignore times (no breaches are raised in the chosen zones during these windows).")
    windows = []
    while True:
        days_text = ask("  Days (all / mon-fri / sat,sun), Enter when done: ").strip()
        if not days_text:
            return windows
        try:
            days = parse_days(days_text)
            start = parse_clock(ask("  From (HH:MM): "))
            end = parse_clock(ask("  To (HH:MM, may be past midnight): "))
        except (ValueError, IndexError):
            print("  Invalid day or time, try again.")
            continue
        zones_text = ask(f"  Zones ({', '.join(zone_names)}), Enter = all: ").strip()
        zones = [name.strip() for name in zones_text.split(",") if name.strip()]
        lookup = {name.lower(): name for name in zone_names}
        unknown = [name for name in zones if name.lower() not in lookup]
        if unknown:
            print(f"  Unknown zone(s): {', '.join(unknown)}")
            continue
        windows.append({"days": days, "start": start, "end": end, "zones": [lookup[name.lower()] for name in zones]})
        print(f"  Added: {format_days(days)} {start}-{end} {', '.join(windows[-1]['zones']) or 'all zones'}")


def describe(profile):
    detect = [zone for zone in profile["zones"] if zone["kind"] == DETECT]
    lines = [f"\nSetup '{profile['name']}':"]
    for zone in detect:
        lines.append(f"  zone '{zone['name']}': {', '.join(zone.get('classes') or profile['classes'])}")
    lines.append(f"  ignore zones: {sum(zone['kind'] == IGNORE for zone in profile['zones'])}")
    for window in profile["ignore_times"]:
        lines.append(
            f"  ignore {format_days(window['days'])} {window['start']}-{window['end']}"
            f" ({', '.join(window['zones']) or 'all zones'})"
        )
    enabled = [kind for kind in ("covered", "moved", "offline") if profile["tamper"][kind]]
    lines.append(f"  tamper alerts: {', '.join(enabled) or 'off'}")
    return "\n".join(lines)


def run_wizard(source, frame, navigate, reference_path, live, default_name, display):
    print("\n=== Secure-state setup ===")
    name = safe_name(ask(f"Setup name [{default_name}]: ").strip() or default_name)
    profile = new_profile(name, source)
    profile["zones"] = ask_zones(frame, navigate, reference_path, display)
    detect = [zone for zone in profile["zones"] if zone["kind"] == DETECT]
    print("\nStep: objects that count as a breach.")
    profile["classes"] = ask_groups("Which objects?", ["person"])
    if len(detect) > 1 and not ask_yes("Same objects for all zones?"):
        for zone in detect:
            zone["classes"] = ask_groups(f"Objects for zone '{zone['name']}'?", profile["classes"])
    profile["ignore_times"] = ask_ignore_times([zone["name"] for zone in detect])
    print("\nStep: camera tamper alerts.")
    for key, question in TAMPER_QUESTIONS + ([OFFLINE_QUESTION] if live else []):
        profile["tamper"][key] = ask_yes(question)
    print(describe(profile))
    print(f"Saved to {save_profile(profile)}")
    return profile
