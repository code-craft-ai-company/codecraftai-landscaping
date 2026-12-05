"""
    Regression tests for how the :class:`VPNCoordinatorCoupling` picks the control plane
    record of a landscape device.

      * a hostname that more than one peer carries does not match a device, the peer that
        was listed last does not take over the overlay address of the device;
      * the tags that a device is matched on are its ``vpn_advertise_tags``, its feature
        tags are not VPN tags.
"""

from typing import Any, List, Optional

from ccai.testbase import verification

from ccai.interfaces.ivpncontrolplane import VPNDeviceRecord

from ccai.landscaping.addressing.deviceaddressset import DeviceAddressSet
from ccai.landscaping.coupling.aspectslandscapecoupling import AspectsLandscapeCoupling
from ccai.landscaping.coupling.exceptions import VPNCoordinatorAmbiguousMatchError
from ccai.landscaping.coupling.vpncoordinatorcoupling import VPNCoordinatorCoupling


PROVIDER = "tailscale"


class _FakeControlPlane:
    """
        A stand-in for a VPN control plane, that lists the records it was created with.
    """

    def __init__(self, records: List[VPNDeviceRecord]) -> None:
        """
            Records the device records of the control plane.

            :param records: The device records that ``list_devices`` returns.
        """
        self._records = list(records)
        return

    def list_devices(self, **kwargs) -> List[VPNDeviceRecord]:
        """
            Lists the device records of the control plane.

            :returns: A copy of the list of the device records.
        """
        rtnval = list(self._records)
        return rtnval


class _FakeLandscapeDevice:
    """
        A stand-in for a landscape device, with the attributes that a :class:`LandscapeDevice`
        has for the VPN coupling.  It has no ``tags`` attribute, like the real device.
    """

    FEATURE_TAGS: List[str] = []

    def __init__(self, hostname: Optional[str], vpn_advertise_tags: Optional[List[str]] = None) -> None:
        """
            Creates the device stand-in.

            :param hostname: The host name of the device.
            :param vpn_advertise_tags: The tags that the device declares under 'vpn.advertise_tags'.
        """
        self.hostname = hostname
        self.vpn_advertise_tags = list(vpn_advertise_tags) if vpn_advertise_tags is not None else []
        self.addresses = DeviceAddressSet()
        self.device_config = {}
        self.full_identifier = hostname if hostname is not None else "device"
        return


def _build_coupling(records: List[VPNDeviceRecord]) -> VPNCoordinatorCoupling:
    """
        Builds a coupling on a control plane that lists the records given.

        :param records: The device records of the control plane.

        :returns: A :class:`VPNCoordinatorCoupling` instance.
    """
    coupling = VPNCoordinatorCoupling(provider=PROVIDER, control_plane=_FakeControlPlane(records))
    return coupling


# ---------------------------------------------------------------------------
# A hostname that more than one peer carries
# ---------------------------------------------------------------------------


def test_a_duplicated_hostname_raises_when_strict() -> None:
    device = _FakeLandscapeDevice("alpha")

    records = [
        VPNDeviceRecord(device_id="genuine", hostname="alpha", overlay_address="100.64.0.1"),
        VPNDeviceRecord(device_id="impostor", hostname="Alpha", overlay_address="100.64.0.66")
    ]
    coupling = _build_coupling(records)

    raised = None
    try:
        coupling.couple(devices=[device])
    except VPNCoordinatorAmbiguousMatchError as xcpt:
        raised = xcpt

    verification.assert_true(raised is not None)
    verification.assert_true("genuine" in str(raised))
    verification.assert_true("impostor" in str(raised))
    verification.assert_equal(device.addresses.overlay(provider=PROVIDER), None)
    return


def test_a_duplicated_hostname_is_recorded_and_left_unmatched_when_lenient() -> None:
    device_alpha = _FakeLandscapeDevice("alpha")
    device_bravo = _FakeLandscapeDevice("bravo")

    records = [
        VPNDeviceRecord(device_id="genuine", hostname="alpha", overlay_address="100.64.0.1"),
        VPNDeviceRecord(device_id="b", hostname="bravo", overlay_address="100.64.0.2"),
        VPNDeviceRecord(device_id="impostor", hostname="alpha", overlay_address="100.64.0.66")
    ]
    coupling = _build_coupling(records)

    lenient = AspectsLandscapeCoupling(raise_on_ambiguous=False)
    result = coupling.couple(devices=[device_alpha, device_bravo], aspects=lenient)

    # The device whose hostname is claimed twice gets no overlay address from either peer
    verification.assert_equal(device_alpha.addresses.overlay(provider=PROVIDER), None)
    verification.assert_equal(result.ambiguous_tag_matches, ["alpha"])
    verification.assert_equal(result.unmatched, 1)

    # The other devices are matched as before
    verification.assert_equal(device_bravo.addresses.overlay(provider=PROVIDER), "100.64.0.2")
    verification.assert_equal(result.updated, 1)
    return


def test_a_duplicated_hostname_is_not_matched_by_a_tag_instead() -> None:
    device = _FakeLandscapeDevice("alpha", vpn_advertise_tags=["tag:lab"])

    records = [
        VPNDeviceRecord(device_id="genuine", hostname="alpha", overlay_address="100.64.0.1"),
        VPNDeviceRecord(device_id="impostor", hostname="alpha", overlay_address="100.64.0.66", tags=["tag:lab"])
    ]
    coupling = _build_coupling(records)

    lenient = AspectsLandscapeCoupling(raise_on_ambiguous=False)
    result = coupling.couple(devices=[device], aspects=lenient)

    verification.assert_equal(device.addresses.overlay(provider=PROVIDER), None)
    verification.assert_equal(result.updated, 0)
    return


def test_the_same_record_listed_twice_is_not_a_collision() -> None:
    device = _FakeLandscapeDevice("alpha")

    records = [
        VPNDeviceRecord(device_id="a", hostname="alpha", overlay_address="100.64.0.1"),
        VPNDeviceRecord(device_id="a", hostname="alpha", overlay_address="100.64.0.1")
    ]
    coupling = _build_coupling(records)

    result = coupling.couple(devices=[device])

    verification.assert_equal(device.addresses.overlay(provider=PROVIDER), "100.64.0.1")
    verification.assert_equal(result.updated, 1)
    return


def test_a_duplicated_hostname_that_no_device_has_does_not_matter() -> None:
    device = _FakeLandscapeDevice("bravo")

    records = [
        VPNDeviceRecord(device_id="x1", hostname="laptop", overlay_address="100.64.0.8"),
        VPNDeviceRecord(device_id="x2", hostname="laptop", overlay_address="100.64.0.9"),
        VPNDeviceRecord(device_id="b", hostname="bravo", overlay_address="100.64.0.2")
    ]
    coupling = _build_coupling(records)

    result = coupling.couple(devices=[device])

    verification.assert_equal(device.addresses.overlay(provider=PROVIDER), "100.64.0.2")
    verification.assert_equal(result.ambiguous_tag_matches, [])
    return


# ---------------------------------------------------------------------------
# The tags that a device is matched on
# ---------------------------------------------------------------------------


def test_a_device_is_matched_on_its_vpn_advertise_tags() -> None:
    device = _FakeLandscapeDevice(None, vpn_advertise_tags=["tag:db"])

    records = [
        VPNDeviceRecord(device_id="db", hostname="db-peer", overlay_address="100.64.0.5", tags=["tag:db"]),
        VPNDeviceRecord(device_id="web", hostname="web-peer", overlay_address="100.64.0.6", tags=["tag:web"])
    ]
    coupling = _build_coupling(records)

    result = coupling.couple(devices=[device])

    verification.assert_equal(device.addresses.overlay(provider=PROVIDER), "100.64.0.5")
    verification.assert_equal(result.updated, 1)
    return


def test_feature_tags_are_not_used_as_vpn_tags() -> None:
    class _FeatureTaggedDevice(_FakeLandscapeDevice):
        """
            A device type that has a feature tag which is also the tag of a peer.
        """
        FEATURE_TAGS = ["tag:web"]

    device = _FeatureTaggedDevice(None)

    records = [
        VPNDeviceRecord(device_id="web", hostname="web-peer", overlay_address="100.64.0.6", tags=["tag:web"])
    ]
    coupling = _build_coupling(records)

    result = coupling.couple(devices=[device])

    verification.assert_equal(device.addresses.overlay(provider=PROVIDER), None)
    verification.assert_equal(result.unmatched, 1)
    return
