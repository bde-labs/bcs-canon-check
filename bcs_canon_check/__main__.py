import sys
from . import FixtureError, evaluate_fixture, format_json, format_text, load_fixture_file, summarize


def main(args: list[str]) -> int:
    json_output = False
    files = []
    options = True
    for arg in args:
        if options and arg == '--':
            options = False
        elif options and arg == '--json':
            json_output = True
        elif options and arg.startswith('-'):
            raise FixtureError('unknown option')
        else:
            files.append(arg)
    if not files:
        raise FixtureError('missing file')
    fixtures = [(name, load_fixture_file(name)) for name in files]
    cases = []
    for name, fixture in fixtures:
        cases.extend(evaluate_fixture(fixture, name))
    sys.stdout.write(format_json(cases) if json_output else format_text(cases))
    return int(summarize(cases)['mismatches'] > 0)


def main_cli() -> int:
    try:
        return main(sys.argv[1:])
    except (FixtureError, RecursionError) as exc:
        print(f'error: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main_cli())
