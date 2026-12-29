import argparse
import logging
import sys
import sqlite3
from .bot import main
from .core import APIError

def cli():
    p=argparse.ArgumentParser(description="Ayla Recommends pilot worker")
    group=p.add_mutually_exclusive_group()
    group.add_argument("--check-config",action="store_true",help="Validate env and SQLite without external calls")
    group.add_argument("--preflight",action="store_true",help="Check config, SQLite, Telegram and model availability; no polling or inference")
    a=p.parse_args()
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s")
    try:main(a.check_config,a.preflight)
    except (ValueError,RuntimeError,APIError) as ex:
        # Errors are controlled and never include keys or raw API bodies.
        logging.error("%s",ex);return 1
    except (OSError,sqlite3.Error) as ex:
        logging.error("preflight configuration/database access failed type=%s",type(ex).__name__);return 1
    except Exception as ex:
        logging.error("startup unexpected internal error type=%s",type(ex).__name__);return 1
    return 0
if __name__=="__main__":sys.exit(cli())
