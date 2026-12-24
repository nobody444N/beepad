"""python -m app.tools hash  -> generates MASTER_PASSWORD_HASH (value ready for .env / compose)"""
import getpass, sys
from .security import hash_password

if len(sys.argv) > 1 and sys.argv[1] == "hash":
    p1 = getpass.getpass("Master password: ")
    if p1 != getpass.getpass("Confirm: "):
        sys.exit("Passwords differ.")
    print(hash_password(p1))
    print("^ copy into .env between SINGLE QUOTES: MASTER_PASSWORD_HASH='...'", file=sys.stderr)
