"""
    .. module:: landscapeparameters
    :platform: Darwin, Linux, Unix, Windows
    :synopsis: Module containing the :class:`LandscapeActivationParams` class which provides an
    overloadable and function signature friendly way to provide customizable parameters
    to the landscape startup functions.

    .. moduleauthor:: Myron Walker <myron.walker@gmail.com>

"""

__author__ = "Myron Walker"
__copyright__ = "Copyright 2025, Code Craft AI LLC"
__credits__ = []


from types import SimpleNamespace

class LandscapeActivationParams(SimpleNamespace):
    """
        Parameter set used to control landscape activation behavior.

        ``require_all_declarations``: when ``True``, a device, serial or service declaration of the
        landscape whose type has no registered coordinator coupling fails the integration with a
        :class:`ConfigurationError` that lists the declarations.  The default, ``False``, logs a
        warning and skips them, because a run only registers the couplings that its tests use.

        ``allow_missing_devices``: when ``True``, the devices that fail while connectivity is
        established, and the declared devices that a coordinator reports as not found, are logged as
        errors.  The default, ``False``, raises a :class:`ConfigurationError` for a declared device
        that was not found (the configuration is wrong) and a ``RuntimeError`` for a device that
        failed; when both occur the :class:`ConfigurationError` is raised and lists both.

        ``allow_unknown_devices``: when ``True``, coordinators may add the devices that they discover
        at run time, devices the configuration does not declare, with
        :meth:`LandscapeIntegrationLayer.register_discovered_device`; a coupling that sets
        ``discovers_unknown_devices`` gets its coordinator even when no device of its type is declared
        (discovery mode).  The default, ``False``, rejects such a registration with a
        :class:`SemanticError`.
    """

    require_all_declarations: bool=False
    disable_device_activation: bool=False
    disable_service_activation: bool=False
    allow_missing_devices: bool=False
    allow_unknown_devices: bool=False
    allow_missing_services: bool=False
    allow_unknown_services: bool=False
    validate_features: bool=True
    validate_topology: bool=True

DEFAULT_LANDSCAPE_ACTIVATION_PARAMS = LandscapeActivationParams()
