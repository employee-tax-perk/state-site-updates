# State site updates

The [State Payroll Setup](https://state-payroll-setup.netlify.app) page reads `updates.json` from here to show which states' payroll tax sign-up sites are closed right now, and which ones opened again.

`check.py` opens each state's sign-up page three times each workday (see `.github/workflows/check.yml`). A site counts as closed only after two bad checks in a row, at least 75 minutes apart, and as open again the same way. Some states block automatic checks. Those are listed under `skip`.

Everything here comes from the states' own public pages. There is no client information in this repository.

**To change the wording for a closing,** edit its entry in `notes.json`. The next check picks it up.

**To run a check now,** open the Actions tab, pick "Check the state sites" and press "Run workflow."
