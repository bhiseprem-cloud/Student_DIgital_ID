# CampusID - Blockchain-Based Digital ID System

CampusID is a classroom demonstration that issues student Digital IDs and lets a verifier check whether a credential is current. Flask serves the web app, SQLite stores student details, and a Solidity contract on a local Ganache chain stores only each Digital ID and a SHA-256 fingerprint of its details.

## Features

- Student registration with input validation and a randomly generated Digital ID.
- QR code generated immediately after registration and available for download.
- Public status checks by Digital ID, QR camera scan, or QR image upload.
- Admin login with approve, reject, and revoke actions.
- Approval and revocation recorded as signed transactions on Ganache.
- Verification compares current student details against the fingerprint recorded on-chain.
- Names and student numbers are not written to the blockchain or displayed on the public verified page.

## How it works

1. Flask validates the registration form, creates a Digital ID, computes a deterministic SHA-256 fingerprint, and saves the student details with `pending` status in SQLite.
2. The app generates a QR code linking to that Digital ID's public verification page. The student can download it on the registration confirmation page. Scanning it while pending displays `PENDING`; after approval, the same QR displays the current credential result.
3. An administrator signs in and approves the request. Flask sends the ID and fingerprint in a signed transaction to the deployed contract. Once the transaction is mined successfully, SQLite is updated to `verified`.
4. A public verification checks the SQLite record and blockchain record. It recalculates the fingerprint from the current fields and compares it with the database and on-chain hashes. A changed record or revoked identity does not verify.
5. Rejecting a request is an SQLite status update because rejected requests were never registered on-chain. Revocation is a blockchain transaction followed by a SQLite status update.

The contract stores no name, student number, or academic details. SQLite remains local to the app machine. This project is intended for local learning and demonstration, not production identity management.

## Project files

```text
Digital_ID/
|-- app.py                  Flask routes and web application
|-- database.py             SQLite initialization and connections
|-- identity.py             Registration validation and SHA-256 fingerprint
|-- blockchain.py           Web3 connection and contract operations
|-- deploy.py               Compile and deploy the Solidity contract
|-- requirements.txt        Python dependencies
|-- .env.example            Safe configuration template
|-- contracts/
|   `-- DigitalID.sol       Smart contract
|-- templates/              Jinja HTML pages
|-- static/
|   |-- css/style.css       Page styling
|   `-- js/script.js        QR scanning/upload and browser interactions
|-- tests/
|   |-- test_app.py         Route tests with mocked blockchain calls
|   `-- run_ganache_e2e.py  Live Ganache integration test
`-- README.md
```

Runtime files such as `.env`, `students.db`, compiler downloads, deployment artifacts, QR images, and the virtual environment are local and excluded from Git.

## Requirements

- Windows 10/11 (instructions below use PowerShell)
- Python 3.10 or newer
- Node.js LTS and Ganache Desktop
- A running Ganache Quickstart workspace (default RPC: `http://127.0.0.1:7545`)

## First-time setup

Open PowerShell in the project folder and create the environment:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

If PowerShell blocks activation for this terminal, run:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

### Configure the local Ganache account

In Ganache, choose a funded local account. Use this same account to deploy the contract and to sign admin transactions. These are disposable local development keys; do not use a real or funded wallet.

```powershell
Copy-Item .env.example .env
notepad .env
```

Replace the placeholders in `.env`:

- `FLASK_SECRET_KEY`: a long random secret used to sign Flask sessions.
- `ADMIN_USERNAME` and `ADMIN_PASSWORD`: credentials for the website admin login.
- `GANACHE_URL`: the active Ganache workspace RPC URL.
- `ADMIN_WALLET` and `ADMIN_PRIVATE_KEY`: address and private key for the same Ganache account.
- Keep `CONTRACT_ADDRESS` empty before the first deployment.
- `PUBLIC_BASE_URL`: address used inside QR codes. `localhost` works only on the machine running the app. For another device, use a reachable local network address.

The Flask secret key is not a blockchain private key. Never put it in `ADMIN_PRIVATE_KEY`.

### Deploy and start

Keep Ganache running and deploy the contract:

```powershell
python deploy.py
```

The script compiles Solidity 0.8.20, deploys the contract, creates `artifacts\DigitalID.json`, and writes the new contract address into `.env`. Then start Flask:

```powershell
python app.py
```

Open [http://localhost:5000](http://localhost:5000).

## Later runs

1. Start the same Ganache workspace and confirm its RPC URL matches `GANACHE_URL`.
2. Open PowerShell in the project folder and activate the environment:

   ```powershell
   .\.venv\Scripts\Activate.ps1
   ```

3. Start the web app:

   ```powershell
   python app.py
   ```

If Ganache was reset or a new workspace was selected, the previous contract deployment may be gone. Select a funded account, update `ADMIN_WALLET` and `ADMIN_PRIVATE_KEY` to match, run `python deploy.py` again, and reapprove previous records on the new chain.

## Tests

Run route tests without Ganache:

```powershell
python -m unittest discover -s tests -v
```

Run live blockchain integration tests with Ganache running and the contract deployed:

```powershell
python tests\run_ganache_e2e.py
```

## Privacy and limitations

- Student details are kept in the local SQLite database; protect the computer and database file.
- Only a Digital ID, a SHA-256 fingerprint, and revocation state are stored in the contract.
- The blockchain makes approved fingerprints tamper-evident; it cannot prove that submitted information was true. The admin is responsible for validating it.
- QR links and the verification page are public. A Digital ID is a lookup key, not an account password.
- Ganache is local and disposable. Resetting its workspace removes contract state; the SQLite database may still contain old rows.
- The built-in Flask server is for local development. Do not expose it as a production service without additional security and operational work.

## Troubleshooting

- `ModuleNotFoundError`: make sure the project `.venv` is active and install packages with `pip install -r requirements.txt`.
- Solidity download error: check internet access and write permission for the project `.solc` folder, then retry `python deploy.py`.
- Missing contract code: start the intended Ganache workspace and deploy with `python deploy.py`.
- Insufficient funds: in `.env`, use the address and private key of the same funded account shown in the active Ganache workspace.
- Verification returns `INVALID`: check that Ganache is running, the contract address matches the current deployment, and the SQLite details have not changed.
