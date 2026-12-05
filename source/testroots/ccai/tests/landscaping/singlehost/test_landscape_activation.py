"""
    Regression tests for the construction and the activation stages of the
    :class:`Landscape` singleton.

    The ``ccai.landscaping.landscape`` module reads the application singleton when the
    :class:`Landscape` class is defined, so it can only be imported once an application
    persona exists.  ``_import_landscape_module`` imports it as it is when that is the
    case, and with a stand-in for the application singleton when it is not.

    The activation tests do not touch the state of the real :class:`Landscape` class.
    Every test works on a private sub-class that has its own lock, gates and markers,
    and on an instance that is built with ``object.__new__`` and seeded with mock layers.

      * a failed activation stage gives up its claim, so a later call is not blocked
        forever and the threads that were waiting on it are woken up;
      * the configuration stage does not expand an output directory that is not set;
      * a rejected direct ``Landscape()`` call does not leave a half initialized
        singleton behind.
"""

from typing import Any
from unittest.mock import MagicMock

import threading

from ccai.testbase import verification

from ccai.errors.exceptions import SemanticError

from ccai.thisapp.contextpaths import ContextPaths


# The longest that a test waits on a thread that is expected to finish at once
THREAD_JOIN_TIMEOUT = 10


def _import_landscape_module() -> Any:
    """
        Imports the ``ccai.landscaping.landscape`` module.  When no application persona has been
        established, the import is repeated with a stand-in for the application singleton, which
        the class body of the :class:`Landscape` reads.

        :returns: The ``ccai.landscaping.landscape`` module.
    """
    landscape_module = None

    try:
        import ccai.landscaping.landscape as landscape_module
    except SemanticError:
        import ccai.thisapp.wellknown as thisapp_wellknown

        original_singleton = thisapp_wellknown.ThisApplicationSingleton
        thisapp_wellknown.ThisApplicationSingleton = MagicMock()
        try:
            import ccai.landscaping.landscape as landscape_module
        finally:
            thisapp_wellknown.ThisApplicationSingleton = original_singleton

    return landscape_module


def _build_isolated_landscape(output_directory: Any = None, log_declarations: bool = False) -> Any:
    """
        Builds an instance of a private sub-class of :class:`Landscape`, that has its own lock,
        gates and markers, mock layers and a mock application context.

        :param output_directory: The value that the application context has for the output directory.
        :param log_declarations: The value that the application context has for the behavior that
                                 records the configuration declarations.

        :returns: A test-ready instance of the private landscape type.
    """
    landscape_module = _import_landscape_module()

    def _context_lookup(path: str, default: Any = None, raise_error: bool = False) -> Any:
        found = default
        if path == ContextPaths.BEHAVIORS_LOG_CONFIGURATION:
            found = log_declarations
        elif path == ContextPaths.OUTPUT_DIRECTORY:
            found = output_directory
        return found

    fake_app = MagicMock()
    fake_app.context.lookup.side_effect = _context_lookup

    class _IsolatedLandscape(landscape_module.Landscape):
        """
            A landscape type whose class state is not shared with the real landscape type.
        """
        this_app = fake_app
        landscape_lock = threading.RLock()
        configuring_thread_id = None
        _configured_gate = threading.Event()
        _integration_gate = None
        _operational_gate = None

    lscape = object.__new__(_IsolatedLandscape)

    lscape._layer_install = MagicMock()
    lscape._layer_configuration = MagicMock()
    lscape._layer_integration = MagicMock()
    lscape._layer_operational = MagicMock()
    lscape._topology_description = MagicMock()

    lscape._landscape_configure_complete = False
    lscape._landscape_integrate_complete = False
    lscape._landscape_startup_complete = False

    return lscape


def _call_and_capture(target: Any) -> dict:
    """
        Calls the target on a daemon thread, so that a call that never returns fails the test
        rather than hanging the test run.

        :param target: The function to call, which takes no parameters.

        :returns: A dictionary with 'finished', which says if the call returned or raised in time,
                  and 'error', the exception that the call raised or ``None``.
    """
    outcome = {"finished": False, "error": None}

    def _runner() -> None:
        try:
            target()
        except BaseException as xcpt: # pylint: disable=broad-except
            # The exception is handed to the test, which asserts on it
            outcome["error"] = xcpt
        return

    worker = threading.Thread(target=_runner, daemon=True)
    worker.start()
    worker.join(THREAD_JOIN_TIMEOUT)

    outcome["finished"] = not worker.is_alive()

    return outcome


# ---------------------------------------------------------------------------
# A failed activation stage gives up its claim
# ---------------------------------------------------------------------------


def test_a_failed_configuration_does_not_block_the_next_call() -> None:
    lscape = _build_isolated_landscape()
    lscape._layer_configuration.load_landscape.side_effect = RuntimeError("the landscape file is broken")

    first = _call_and_capture(lscape.activate_configuration)

    verification.assert_true(first["finished"])
    verification.assert_true(isinstance(first["error"], RuntimeError))
    verification.assert_equal(type(lscape).configuring_thread_id, None)
    verification.assert_equal(lscape._landscape_configure_complete, False)

    # The second call makes its own attempt, it does not wait forever on the failed one
    lscape._layer_configuration.load_landscape.side_effect = None

    second = _call_and_capture(lscape.activate_configuration)

    verification.assert_true(second["finished"])
    verification.assert_equal(second["error"], None)
    verification.assert_equal(lscape._landscape_configure_complete, True)
    verification.assert_true(type(lscape)._configured_gate.is_set())

    # A call after a successful configuration returns at once
    third = _call_and_capture(lscape.activate_configuration)

    verification.assert_true(third["finished"])
    verification.assert_equal(third["error"], None)
    verification.assert_equal(lscape._layer_configuration.load_landscape.call_count, 2)
    return


def test_a_failed_integration_does_not_block_the_next_call() -> None:
    lscape = _build_isolated_landscape()
    lscape._layer_integration.initialize_landscape.side_effect = RuntimeError("a device could not be created")

    first = _call_and_capture(lscape.activate_integration)

    verification.assert_true(first["finished"])
    verification.assert_true(isinstance(first["error"], RuntimeError))
    verification.assert_equal(type(lscape)._integration_gate, None)
    verification.assert_equal(lscape._landscape_integrate_complete, False)

    lscape._layer_integration.initialize_landscape.side_effect = None

    second = _call_and_capture(lscape.activate_integration)

    verification.assert_true(second["finished"])
    verification.assert_equal(second["error"], None)
    verification.assert_equal(lscape._landscape_integrate_complete, True)
    verification.assert_true(type(lscape)._integration_gate.is_set())
    return


def test_a_failed_operations_activation_does_not_block_the_next_call() -> None:
    lscape = _build_isolated_landscape()
    lscape._layer_operational.activate_coordinators.side_effect = RuntimeError("a coordinator did not activate")

    first = _call_and_capture(lscape.activate_operations)

    verification.assert_true(first["finished"])
    verification.assert_true(isinstance(first["error"], RuntimeError))
    verification.assert_equal(type(lscape)._operational_gate, None)

    lscape._layer_operational.activate_coordinators.side_effect = None

    second = _call_and_capture(lscape.activate_operations)

    verification.assert_true(second["finished"])
    verification.assert_equal(second["error"], None)
    verification.assert_true(type(lscape)._operational_gate.is_set())
    verification.assert_equal(lscape._layer_operational.validate_topology.call_count, 1)
    return


def test_a_thread_waiting_on_a_failed_configuration_is_woken_and_configures() -> None:
    lscape = _build_isolated_landscape()

    first_attempt_started = threading.Event()
    release_first_attempt = threading.Event()
    attempt_count = {"count": 0}

    def _load_landscape(activation_params: Any) -> None:
        attempt_count["count"] += 1
        if attempt_count["count"] == 1:
            # The first attempt holds the claim until the test lets it fail
            first_attempt_started.set()
            release_first_attempt.wait(THREAD_JOIN_TIMEOUT)
            raise RuntimeError("the landscape file is broken")
        return

    lscape._layer_configuration.load_landscape.side_effect = _load_landscape

    first_outcome = {"error": None}
    second_outcome = {"error": None}

    def _run_first() -> None:
        try:
            lscape.activate_configuration()
        except RuntimeError as xcpt:
            first_outcome["error"] = xcpt
        return

    def _run_second() -> None:
        try:
            lscape.activate_configuration()
        except RuntimeError as xcpt:
            second_outcome["error"] = xcpt
        return

    first_thread = threading.Thread(target=_run_first, daemon=True)
    first_thread.start()
    verification.assert_true(first_attempt_started.wait(THREAD_JOIN_TIMEOUT))

    # The second thread finds the claim taken and waits on the first attempt
    second_thread = threading.Thread(target=_run_second, daemon=True)
    second_thread.start()

    release_first_attempt.set()

    first_thread.join(THREAD_JOIN_TIMEOUT)
    second_thread.join(THREAD_JOIN_TIMEOUT)

    verification.assert_equal(first_thread.is_alive(), False)
    verification.assert_equal(second_thread.is_alive(), False)

    # The failure went to the thread that made the attempt, the waiting thread configured the landscape
    verification.assert_true(isinstance(first_outcome["error"], RuntimeError))
    verification.assert_equal(second_outcome["error"], None)
    verification.assert_equal(attempt_count["count"], 2)
    verification.assert_equal(lscape._landscape_configure_complete, True)
    return


# ---------------------------------------------------------------------------
# The output directory is optional
# ---------------------------------------------------------------------------


def test_configuration_without_an_output_directory_records_nothing() -> None:
    lscape = _build_isolated_landscape(output_directory=None, log_declarations=True)

    outcome = _call_and_capture(lscape.activate_configuration)

    verification.assert_true(outcome["finished"])
    verification.assert_equal(outcome["error"], None)
    verification.assert_equal(lscape._layer_configuration.record_configuration.call_count, 0)
    verification.assert_equal(lscape._landscape_configure_complete, True)
    return


def test_configuration_with_an_output_directory_records_the_declarations() -> None:
    lscape = _build_isolated_landscape(output_directory="landscape-output", log_declarations=True)

    outcome = _call_and_capture(lscape.activate_configuration)

    verification.assert_true(outcome["finished"])
    verification.assert_equal(outcome["error"], None)
    verification.assert_equal(lscape._layer_configuration.record_configuration.call_count, 1)

    recorded_to = lscape._layer_configuration.record_configuration.call_args[0][0]
    verification.assert_true(recorded_to.endswith("landscape-output"))
    return


def test_configuration_does_not_call_the_environment_hook_of_the_couplings() -> None:
    lscape = _build_isolated_landscape()
    lscape._layer_configuration.landscape_info = {"apod": {"clients": []}}

    coupling = MagicMock()
    lscape._layer_install.installed_integration_couplings = {"apod:clients:deviceType:fake": coupling}

    outcome = _call_and_capture(lscape.activate_configuration)

    verification.assert_true(outcome["finished"])
    verification.assert_equal(outcome["error"], None)
    verification.assert_equal(lscape._landscape_configure_complete, True)

    # The sequencer calls the hook, once, after 'attach_to_framework'; the configuration stage does not
    verification.assert_equal(lscape._layer_configuration.attach_to_environment.call_count, 0)
    verification.assert_equal(coupling.attach_to_environment.call_count, 0)
    return


# ---------------------------------------------------------------------------
# A rejected direct construction
# ---------------------------------------------------------------------------


def test_a_rejected_direct_construction_does_not_leave_a_singleton() -> None:
    landscape_module = _import_landscape_module()
    Landscape = landscape_module.Landscape

    saved_instance = Landscape.instance
    saved_initialized = Landscape.instance_initialized
    saved_landscape_type = Landscape.landscape_type

    Landscape.instance = None
    Landscape.instance_initialized = False
    Landscape.landscape_type = None

    try:
        raised = None
        try:
            # Only the 'LandscapeSingleton' function is allowed to create the landscape
            Landscape()
        except SemanticError as xcpt:
            raised = xcpt

        verification.assert_true(raised is not None)

        # Nothing is left behind for a later call to pick up as if it was initialized
        verification.assert_equal(Landscape.instance, None)
        verification.assert_equal(Landscape.instance_initialized, False)
    finally:
        Landscape.instance = saved_instance
        Landscape.instance_initialized = saved_initialized
        Landscape.landscape_type = saved_landscape_type

    return
