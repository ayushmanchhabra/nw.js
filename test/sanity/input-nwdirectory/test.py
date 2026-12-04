import os  # Build paths, set the bus env var, and group-kill the portal.
import shutil  # Check for dbus-run-session and remove the temp folder.
import signal  # Send SIGTERM to the portal's process group on cleanup.
import subprocess  # Run the stand-in portal under its own D-Bus session.
import sys  # Adjust the import path, read the platform, and set the exit code.
import tempfile  # Create the throwaway folder the portal "picks".

# The portal stand-in and NW.js's portal file dialogs are Linux-only, so skip (pass) elsewhere.
if sys.platform != "linux":
    sys.exit(0)

# Without a private session bus there is no way to answer the dialog, so skip rather than fail.
if shutil.which("dbus-run-session") is None:
    sys.exit(0)

# nw_util sits one directory up; put it on the path so get_configured_webdriver imports.
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from nw_util import get_configured_webdriver  # Shared helper that wires chromedriver to NW.js.

from selenium.webdriver.chrome.options import Options  # Pass nwapp= to NW.js.
from selenium.webdriver.common.by import By  # Locate the label and result by id.
from selenium.webdriver.support.ui import WebDriverWait  # Wait for the change handler to run.
from selenium.webdriver.support import expected_conditions as EC  # Condition: result has the folder name.

# This test's directory, which holds index.html, package.json and the portal.
testdir = os.path.dirname(os.path.abspath(__file__))

# A throwaway parent directory, deleted at the end of the run.
workdir = tempfile.mkdtemp(prefix="input-nwdirectory-")
# The folder the dialog will report as picked.
picked = os.path.join(workdir, "picked")
# Create it so the path resolves to a real directory.
os.mkdir(picked)
# A file inside proves it is a real, non-empty folder, like a user's pick.
open(os.path.join(picked, "file.txt"), "w").close()

# Start the stand-in portal on its own bus; it answers the folder dialog with `picked`.
portal = subprocess.Popen(
    ["dbus-run-session", "--", "python3",
     os.path.join(testdir, "file_chooser_portal.py"), picked],
    stdout=subprocess.PIPE,  # Read the bus address it prints on its first line.
    text=True,  # Decode that output as text, not bytes.
    preexec_fn=os.setsid,  # New process group, so one kill stops dbus-run-session and the portal.
)

try:
    # The portal prints its D-Bus session address once it owns the portal name.
    bus_address = portal.stdout.readline().strip()
    # Fail loudly if the portal never came up, instead of hanging on the dialog.
    assert bus_address, "file_chooser_portal.py did not print a bus address"
    # Point NW.js at that bus; chromedriver passes this environment on to NW.js.
    os.environ["DBUS_SESSION_BUS_ADDRESS"] = bus_address

    # Options for the NW.js app; headed, because headless NW.js cancels file dialogs.
    options = Options()
    # Tell NW.js which app to load.
    options.add_argument("nwapp=" + testdir)
    # Build the driver; the helper finds nw/chromedriver from the CHROMEDRIVER env.
    driver = get_configured_webdriver(chrome_options_instance=options)
    try:
        # Click the label to open the folder picker (the file input itself cannot be clicked).
        driver.find_element(By.ID, "choose").click()
        # Wait for the pick to arrive; an unfixed build crashes here, failing the wait.
        WebDriverWait(driver, 30).until(
            EC.text_to_be_present_in_element((By.ID, "result"), "picked")
        )
        # nwdirectory returns the folder itself, so the result is exactly the folder's name.
        assert driver.find_element(By.ID, "result").text == "picked"
    finally:
        # Always close NW.js, even when the wait or assertion failed.
        driver.quit()
finally:
    # Stop the portal and its private bus by killing the whole process group.
    os.killpg(portal.pid, signal.SIGTERM)
    # Remove the temp folder tree so the test leaves nothing behind.
    shutil.rmtree(workdir, ignore_errors=True)
