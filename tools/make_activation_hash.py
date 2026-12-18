"""Generate a replacement ACTIVATION_CODE_HASH for private POS settings."""
from getpass import getpass

from setup_pos import activation_hash


if __name__ == "__main__":
    print(activation_hash(getpass("New activation code: ")))
