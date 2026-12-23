"""The releases this project knows, identified by the SHA-1 of the dump."""

import hashlib

# short name -> (SHA-1, game code, revision, description)
RELEASES = {
    "us": ("a5b8bd846725965c588b6fc591f1fe822f7bbdbd", "ASME", 0, "USA"),
    "jp": ("b4fd22fff422cf55fdb693e7ea471f46d23bb584", "ASMJ", 0, "Japan"),
    "us1": ("7bf8a92b259e303899851034d85c531ccdc532e2", "ASME", 1,
            "USA / Australia, revision 1"),
    "jp1": ("699d0ec20951256e8ccd56a2dc9fe107a82f74b8", "ASMJ", 1,
            "Japan, revision 1"),
    "demo": ("3aeda3801fb59b4eef8c016e6178a594c4383ea8", "A23E", 0,
             "USA kiosk demo"),
    "eu": ("1367529f2cb23e76ef295cb1727333ae8f0a6cd7", "ASMP", 0, "Europe"),
    "cn": ("9313d179aca40d0c76b207cc7a7f8dea37ece468", "ASMC", 0, "China"),
    "kr": ("d9847fbc412e68cb078b39c507d08cb73488f0c5", "ASMK", 0, "Korea"),
}


def identify(data):
    """Short name of the release `data` is a dump of, or None."""
    digest = hashlib.sha1(data).hexdigest()
    for name, (sha1, *_rest) in RELEASES.items():
        if sha1 == digest:
            return name
    return None
