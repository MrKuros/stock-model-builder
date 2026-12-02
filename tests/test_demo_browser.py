"""Compatibility entry point for the full hosted-workstation browser test.

Run .venv/bin/python -u -m tests.test_demo_browser, optionally with DEMO_PUBLIC_URL.
The former three-tab demo has been replaced by the full hosted frontend.
"""
from tests.test_hosted_workstation import main

if __name__ == '__main__':
    main()
