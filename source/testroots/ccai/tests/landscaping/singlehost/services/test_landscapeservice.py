"""
    Regression tests for the leasing surface of :class:`LandscapeService`.

      * a service has no ``checkout`` / ``checkin``: services are shared infrastructure,
        they are not in the device pool of the operational layer, so the two methods
        could only ever raise; devices keep theirs.
"""

from ccai.testbase import verification

from ccai.landscaping.landscapedevice import LandscapeDevice
from ccai.landscaping.landscapeservice import LandscapeService


def test_a_service_has_no_checkout_or_checkin() -> None:
    verification.assert_true(not hasattr(LandscapeService, "checkout"))
    verification.assert_true(not hasattr(LandscapeService, "checkin"))

    # Devices are leased exclusively and keep their convenience methods
    verification.assert_true(callable(getattr(LandscapeDevice, "checkout", None)))
    verification.assert_true(callable(getattr(LandscapeDevice, "checkin", None)))
    return
