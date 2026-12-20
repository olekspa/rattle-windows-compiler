"""Link baseline objects, generating native shims for reached AnTT imports."""

import argparse
from pathlib import Path

from . import link_files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--main-crate", required=True)
    parser.add_argument("--compiler")
    parser.add_argument("--max-type-depth", type=int)
    parser.add_argument("-o", "--output", type=Path, required=True)
    parser.add_argument("objects", type=Path, nargs="+")
    args = parser.parse_args()
    try:
        image = link_files(args.objects, args.main_crate, compiler=args.compiler,
                           max_type_depth=args.max_type_depth)
        with args.output.open("xb") as f:
            f.write(image.data)
    except (ValueError, OSError) as e:
        parser.error(str(e))


if __name__ == "__main__":
    main()
