import argparse
import logging
import sys
from .bot import main
from .core import APIError

def cli():
    p=argparse.ArgumentParser(description="Ayla Recommends pilot worker")
    p.add_argument("--check-config",action="store_true",help="Validate env and SQLite without external calls")
    a=p.parse_args()
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s")
    try:main(a.check_config)
    except (ValueError,RuntimeError,APIError) as ex:
        # Errors are controlled and never include keys or raw API bodies.
        logging.error("%s",ex);return 1
    return 0
if __name__=="__main__":sys.exit(cli())
