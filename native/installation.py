"""Remember whether the guide was completed for this installed copy."""

from explore import HERE, STATE

MANIFEST = HERE / 'app.yaml'
GUIDE = STATE / 'guide-installation'
LANGUAGE_SETUP = STATE / 'language-setup-installation'


def installation_key(manifest=MANIFEST):
    identity = manifest.stat()
    return f'{identity.st_dev}:{identity.st_ino}:{identity.st_ctime_ns}'


def guide_due(manifest=MANIFEST, marker=GUIDE):
    try:
        return marker.read_text(encoding='ascii').strip() != installation_key(manifest)
    except OSError:
        return True


def finish_guide(manifest=MANIFEST, marker=GUIDE):
    marker.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    marker.write_text(installation_key(manifest)+'\n',encoding='ascii')
