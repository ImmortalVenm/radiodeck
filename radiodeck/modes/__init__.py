from .acars import AcarsMode
from .adsb import AdsbMode
from .ais import AisMode
from .aprs import AprsMode
from .listen import ListenMode
from .meters import MetersMode
from .noaa import NoaaMode
from .pager import PagerMode
from .sensors import SensorsMode

MODES = {m.name: m for m in (PagerMode(), SensorsMode(), AdsbMode(), AisMode(), AcarsMode(),
                             AprsMode(), MetersMode(), NoaaMode(), ListenMode())}
