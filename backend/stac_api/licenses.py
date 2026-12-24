"""GeoQuery's recorded licence names as the values STAC accepts.

STAC 1.1 wants `license` to be an SPDX identifier, or `other` when there is
none for it. The catalog records what a source calls its own licence, which is
often an SPDX id already, sometimes the same thing spelled with spaces
("CC BY 4.0"), and sometimes not a licence with an identifier at all
("Citation", "License agreement", two licences at once).
"""

import re

OTHER = "other"

# The identifiers used, or likely to be, for the data GeoQuery redistributes.
# Anything not listed becomes `other`: an unrecognized value is always valid
# STAC that way, where passing it through would fail a client's validation.
_SPDX = re.compile(
    r"CC0-1\.0"
    r"|CC-BY(-NC)?(-SA|-ND)?-(1\.0|2\.0|2\.5|3\.0|4\.0)"
    r"|CC-BY-3\.0-IGO|CC-BY-NC-SA-3\.0-IGO"
    r"|ODbL-1\.0|ODC-By-1\.0|PDDL-1\.0"
    r"|OGL-UK-[123]\.0|OGL-Canada-2\.0|etalab-2\.0|NLOD-[12]\.0|DL-DE-BY-2\.0"
    r"|LGPL-3\.0(-only|-or-later)?|GPL-3\.0(-only|-or-later)?|MIT|Apache-2\.0",
)


def stac_license(raw):
    """The STAC `license` for a recorded licence name."""
    candidate = re.sub(r"\s+", "-", (raw or "").strip())
    return candidate if _SPDX.fullmatch(candidate) else OTHER
