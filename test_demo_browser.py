"""Compatibility entry point for the full hosted-workstation browser test.

Run .venv/bin/python -u test_demo_browser.py, optionally with DEMO_PUBLIC_URL.
The former three-tab demo has been replaced by the full hosted frontend.
"""
from test_hosted_workstation import main

if __name__ == '__main__':
    main()
