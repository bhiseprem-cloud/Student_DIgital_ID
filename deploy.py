"""Compile and deploy DigitalID.sol to a running Ganache instance."""
import json
import os
import shutil
from pathlib import Path

from dotenv import load_dotenv
from solcx import compile_source, install_solc
from solcx.install import get_executable
from web3 import Web3

load_dotenv()
ROOT = Path(__file__).parent
VERSION = os.getenv("SOLC_VERSION", "0.8.20")
SOLC_FOLDER = ROOT / ".solc"
SOLC_FOLDER.mkdir(parents=True, exist_ok=True)
SOLC_DIR = SOLC_FOLDER / f"solc-v{VERSION}"
SOLC_BINARY = SOLC_DIR / "solc.exe"
# py-solc-x treats an existing version folder as a complete install. If a
# previous attempt was interrupted, clear only that exact incomplete cache.
if not SOLC_BINARY.is_file() and SOLC_DIR.exists():
    if SOLC_DIR.resolve().parent != SOLC_FOLDER.resolve():
        raise SystemExit("Refusing to clean a Solidity cache path outside .solc.")
    if SOLC_DIR.is_dir():
        shutil.rmtree(SOLC_DIR)
    else:
        SOLC_DIR.unlink()
try:
    install_solc(VERSION, solcx_binary_path=SOLC_FOLDER)
except Exception as exc:
    raise SystemExit(
        f"Could not install Solidity {VERSION}. Check the internet connection and write access to {SOLC_FOLDER}, then run python deploy.py again.\n{exc}"
    ) from exc
solc_binary = get_executable(VERSION, solcx_binary_path=SOLC_FOLDER)
source = (ROOT / "contracts" / "DigitalID.sol").read_text(encoding="utf-8")
# Ganache Desktop's Quickstart workspace uses the Merge hard fork by default.
# Paris bytecode avoids Shanghai-only opcodes such as PUSH0 on that chain.
compiled = compile_source(source, output_values=["abi", "bin"], solc_binary=solc_binary,
                         evm_version="paris")
contract_interface = next(value for key, value in compiled.items() if key.endswith(":DigitalID"))
w3 = Web3(Web3.HTTPProvider(os.getenv("GANACHE_URL", "http://127.0.0.1:7545")))
if not w3.is_connected():
    raise SystemExit("Cannot connect to Ganache. Start Ganache and check GANACHE_URL.")
private_key = os.getenv("ADMIN_PRIVATE_KEY", "")
if not private_key:
    raise SystemExit("Set ADMIN_PRIVATE_KEY in .env (use a local Ganache account).")
try:
    account = w3.eth.account.from_key(private_key)
except Exception as exc:
    raise SystemExit(
        "ADMIN_PRIVATE_KEY is not a valid hexadecimal private key. Copy the raw private key for your Ganache account into .env; it should be 64 hex characters, optionally prefixed with 0x. Do not enter the wallet address or Flask secret key here."
    ) from exc
expected = os.getenv("ADMIN_WALLET", account.address)
if account.address.lower() != expected.lower():
    raise SystemExit("ADMIN_PRIVATE_KEY does not match ADMIN_WALLET")
balance = w3.eth.get_balance(account.address)
max_deployment_fee = 2_000_000 * w3.eth.gas_price
if balance < max_deployment_fee:
    current_eth = w3.from_wei(balance, "ether")
    required_eth = w3.from_wei(max_deployment_fee, "ether")
    raise SystemExit(
        f"The configured admin account has {current_eth:.6f} ETH in this Ganache workspace; deployment may require up to {required_eth:.6f} ETH for gas. In .env, set ADMIN_WALLET and ADMIN_PRIVATE_KEY to the same funded account shown in the currently running Ganache workspace, then retry."
    )
factory = w3.eth.contract(abi=contract_interface["abi"], bytecode=contract_interface["bin"])
tx = factory.constructor().build_transaction({
    "from": account.address,
    "nonce": w3.eth.get_transaction_count(account.address),
    "chainId": w3.eth.chain_id,
    "gas": 2_000_000,
    "gasPrice": w3.eth.gas_price,
})
signed = account.sign_transaction(tx)
tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=120)
if receipt.status != 1:
    raise SystemExit("Contract deployment transaction failed")
(ROOT / "artifacts").mkdir(exist_ok=True)
(ROOT / "artifacts" / "DigitalID.json").write_text(json.dumps({
    "abi": contract_interface["abi"], "bytecode": contract_interface["bin"],
    "address": receipt.contractAddress, "transaction_hash": tx_hash.hex(),
}, indent=2), encoding="utf-8")
env_path = ROOT / ".env"
if env_path.exists():
    env_lines = env_path.read_text(encoding="utf-8").splitlines()
    updated_lines = []
    address_written = False
    for line in env_lines:
        if line.split("=", 1)[0].strip() == "CONTRACT_ADDRESS":
            updated_lines.append(f"CONTRACT_ADDRESS={receipt.contractAddress}")
            address_written = True
        else:
            updated_lines.append(line)
    if not address_written:
        updated_lines.append(f"CONTRACT_ADDRESS={receipt.contractAddress}")
    env_path.write_text("\n".join(updated_lines) + "\n", encoding="utf-8")
print(f"Contract deployed: {receipt.contractAddress}")
print(f"Deployment transaction: {tx_hash.hex()}")
if env_path.exists():
    print("Updated CONTRACT_ADDRESS in .env.")
else:
    print("Set CONTRACT_ADDRESS in .env to the address above.")
