"""
    Regression tests for :meth:`DeviceAddressSet.overlay` when it is called without a
    provider.  The address of the first provider that has a populated address is returned,
    a provider whose address was cleared or is empty does not hide the other providers.
"""

from ccai.testbase import verification

from ccai.interfaces.addressplane import AddressPlane

from ccai.landscaping.addressing.deviceaddressset import DeviceAddressSet


def test_overlay_without_a_provider_skips_a_cleared_first_provider() -> None:
    addr_set = DeviceAddressSet()
    addr_set.set_overlay(provider="tailscale", address="100.64.0.1")
    addr_set.set_overlay(provider="twingate", address="100.96.0.1")

    # Clearing the first provider is what 'decouple' does
    addr_set.set_overlay(provider="tailscale", address=None)

    verification.assert_equal(addr_set.overlay(), "100.96.0.1")
    verification.assert_equal(addr_set.overlay(provider="tailscale"), None)
    verification.assert_equal(addr_set.overlay(provider="twingate"), "100.96.0.1")
    return


def test_overlay_without_a_provider_skips_an_empty_first_provider() -> None:
    addr_set = DeviceAddressSet()
    addr_set.set_overlay(provider="tailscale", address="")
    addr_set.set_overlay(provider="twingate", address="100.96.0.1")

    verification.assert_equal(addr_set.overlay(), "100.96.0.1")
    return


def test_the_overlay_plane_is_populated_when_any_provider_has_an_address() -> None:
    addr_set = DeviceAddressSet()
    addr_set.set_overlay(provider="tailscale", address=None)
    addr_set.set_overlay(provider="twingate", address="100.96.0.1")

    verification.assert_equal(addr_set.has(plane=AddressPlane.OVERLAY), True)
    verification.assert_equal(addr_set.address_for(plane=AddressPlane.OVERLAY), "100.96.0.1")
    return


def test_overlay_without_a_provider_is_none_when_every_provider_is_cleared() -> None:
    addr_set = DeviceAddressSet()
    addr_set.set_overlay(provider="tailscale", address=None)
    addr_set.set_overlay(provider="twingate", address="")

    verification.assert_equal(addr_set.overlay(), None)
    verification.assert_equal(addr_set.has(plane=AddressPlane.OVERLAY), False)
    return


def test_overlay_without_a_provider_still_prefers_the_first_inserted_provider() -> None:
    addr_set = DeviceAddressSet()
    addr_set.set_overlay(provider="tailscale", address="100.64.0.1")
    addr_set.set_overlay(provider="twingate", address="100.96.0.1")

    verification.assert_equal(addr_set.overlay(), "100.64.0.1")
    return
