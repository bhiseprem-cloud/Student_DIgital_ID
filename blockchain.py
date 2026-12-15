"""Web3.py connection and signed transactions for the local Ganache chain."""
import json
import os
from pathlib import Path

from web3 import Web3


def _contract():
    rpc_url = os.getenv("GANACHE_URL", "http://127.0.0.1:7545")
    w3 = Web3(Web3.HTTPProvider(rpc_url, request_kwargs={"timeout": 10}))
    if not w3.is_connected():
        raise RuntimeError(f"Cannot connect to Ganache at {rpc_url}")
    address = os.getenv("CONTRACT_ADDRESS", "")
    private_key = os.getenv("ADMIN_PRIVATE_KEY", "")
    if not address or not private_key:
        raise RuntimeError("Set CONTRACT_ADDRESS and ADMIN_PRIVATE_KEY in .env")
    artifact_path = Path(__file__).parent / "artifacts" / "DigitalID.json"
    if not artifact_path.exists():
        raise RuntimeError("Contract artifact is missing. Run python deploy.py first.")
    artifact = json.loads(artifact_path.read_text(encoding="utf-8"))
    try:
        account = w3.eth.account.from_key(private_key)
    except Exception as exc:
        raise RuntimeError(
            "ADMIN_PRIVATE_KEY is not valid hexadecimal. Copy the raw private key from the local Ganache account details."
        ) from exc
    expected = os.getenv("ADMIN_WALLET", account.address)
    if account.address.lower() != expected.lower():
        raise RuntimeError("ADMIN_PRIVATE_KEY does not match ADMIN_WALLET")
    contract_address = Web3.to_checksum_address(address)
    artifact_address = artifact.get("address")
    if artifact_address and Web3.to_checksum_address(artifact_address) != contract_address:
        raise RuntimeError("CONTRACT_ADDRESS does not match the latest deployment artifact. Run python deploy.py again.")
    if not w3.eth.get_code(contract_address):
        raise RuntimeError("No contract code exists at CONTRACT_ADDRESS. Start Ganache and run python deploy.py.")
    contract = w3.eth.contract(address=contract_address, abi=artifact["abi"])
    return w3, account, contract


def _send(function):
    w3, account, _ = _contract()
    balance = w3.eth.get_balance(account.address)
    if balance == 0:
        raise RuntimeError(
            "The configured admin account has no ETH in the active Ganache workspace. Update ADMIN_WALLET and ADMIN_PRIVATE_KEY in .env to a funded Ganache account."
        )
    nonce = w3.eth.get_transaction_count(account.address, "pending")
    tx = function.build_transaction({
        "from": account.address,
        "nonce": nonce,
        "chainId": w3.eth.chain_id,
        "gas": 300000,
        "gasPrice": w3.eth.gas_price,
    })
    signed = account.sign_transaction(tx)
    tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=120)
    if receipt.status != 1:
        raise RuntimeError("Ganache mined the transaction but it failed")
    return tx_hash.hex()


def register_identity(digital_id, identity_hash):
    _, _, contract = _contract()
    return _send(contract.functions.registerIdentity(digital_id, bytes.fromhex(identity_hash)))


def revoke_identity(digital_id):
    _, _, contract = _contract()
    return _send(contract.functions.revokeIdentity(digital_id))


def get_identity(digital_id):
    _, _, contract = _contract()
    exists, identity_hash, revoked = contract.functions.getIdentity(digital_id).call()
    if not exists:
        return None, False
    # Web3 returns bytes32 as a HexBytes value prefixed with 0x; the database
    # stores the conventional 64-character SHA-256 hex digest without a prefix.
    return identity_hash.hex().removeprefix("0x"), revoked
