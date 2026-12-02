# Started by path (not `-m`) so Python finds `backend` from any folder, e.g. System32 at Windows sign-in.
import os

from backend.launcher import main

if os.environ.get('ACE_ASSISTANT_IMPORT_ONLY'):  # test hook: prove the import works, start nothing
    raise SystemExit(0)
main()
