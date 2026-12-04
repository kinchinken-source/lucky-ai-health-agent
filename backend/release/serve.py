import os
from backend.release.config import ReleaseConfig
from backend.release.runtime import create_protected
app=create_protected(ReleaseConfig.read(os.environ['LUCKY_INSTANCE_ROOT']))
