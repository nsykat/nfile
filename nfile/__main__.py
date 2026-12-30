"""Allow running with `python3 -m nfile`."""
import sys
from nfile.app import main

if __name__ == "__main__":
    sys.exit(main(sys.argv))
