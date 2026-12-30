"""Command line: python -m judgment_scraper download | structure"""

import argparse
import sys

from .config import CONFIG_FILE, logger, setup_logging


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog='judgment-scraper', description='Run one step on the searches in config.yaml.'
    )
    parser.add_argument(
        'step',
        choices=['download', 'structure'],
        help='download: search, download and clean the text; structure: build the tables',
    )
    step = parser.parse_args(argv).step
    if not CONFIG_FILE.exists():
        sys.exit('config.yaml not found. Copy config.example.yaml to config.yaml and edit it.')
    setup_logging()
    if step == 'download':
        from .pipeline import run_all

        logger.info('Running. Keep this window open.')
        run_all()
    else:
        from .tables import structure

        structure()


if __name__ == '__main__':
    main()
