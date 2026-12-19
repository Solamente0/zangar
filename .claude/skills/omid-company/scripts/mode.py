#!/usr/bin/env python3
"""omid-company/scripts/mode.py — get or set the skill's mode and stage switches for this session.

Modes: on (every task goes through the stages), auto (default: the skill
triggers by its description; budget/snapshot hooks active), off (all hooks
silent). Stages: plan, develop, test, qa, done; develop and done always run,
the others can be switched. State lives in $TMPDIR/omid-company-state/<session>.json,
never in a repo. The session is --session, else $CLAUDE_CODE_SESSION_ID, else a
per-project fallback file. Defaults: mode from $OMID_COMPANY_MODE, else config
default_mode; stages from config.json "stages".

  mode.py get | set on|auto|off
  mode.py stages                      print the stage switches
  mode.py stages plan,develop,test    exactly these on (develop and done are always on, even if left out)
  mode.py stages +qa | -qa [+test]    switch single stages (-develop / -done warn and stay on)
  mode.py stages reset                drop the session override (back to config.json)
"""
import argparse
import sys

sys.dont_write_bytecode = True
import _co  # noqa: E402


def stages_line(sid, extra=()):
    flags, warnings = _co.get_stages(sid)
    for w in list(extra) + warnings:
        print(w)
    skipped = [s for s in _co.STAGES if not flags[s]]
    print("omid-company stages: %s (%s)%s" % (
        _co.format_stages(flags), "session " + sid[:8] if sid else "project fallback",
        "" if not skipped else " · skipped: " + ", ".join(skipped)))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], epilog=__doc__.split("\n\n", 1)[1],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["get", "set", "stages"])
    ap.add_argument("spec", nargs="*", help="set: on|auto|off; stages: list, +stage/-stage, or reset")
    ap.add_argument("--session", help="session id (default: $CLAUDE_CODE_SESSION_ID)")
    args, extra = ap.parse_known_args()  # "-qa" is a spec token, not an option
    sid = _co.session_id({"session_id": args.session} if args.session else None)
    spec = args.spec + extra
    if args.action == "stages":  # keep the typed order of +x / -x tokens (argparse splits them apart)
        rest = sys.argv[sys.argv.index("stages") + 1:]
        spec = [t for i, t in enumerate(rest) if t in spec and not (i and rest[i - 1] == "--session")]
    if args.action == "stages":
        warnings = []
        if spec:
            try:
                flags, warnings = _co.parse_stage_spec(spec, _co.get_stages(sid)[0])
            except ValueError as exc:
                ap.error(str(exc))
            _co.set_stages(sid, flags)
        stages_line(sid, warnings)
        return
    if extra:
        ap.error("unrecognized arguments: " + " ".join(extra))
    if args.action == "set":
        if len(spec) != 1 or spec[0] not in _co.MODES:
            ap.error("set needs one mode: on | auto | off")
        _co.set_mode(sid, spec[0])
    print("omid-company mode: %s (%s)" % (_co.get_mode(sid), "session " + sid[:8] if sid else "project fallback"))


if __name__ == "__main__":
    main()
