// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

/// @title DigitalID
/// @notice Stores only a student's Digital ID and SHA-256 hash, never personal data.
contract DigitalID {
    struct Identity {
        bytes32 identityHash;
        bool exists;
        bool revoked;
    }

    address public immutable admin;
    mapping(string => Identity) private identities;

    event IdentityRegistered(string indexed digitalId, bytes32 identityHash);
    event IdentityRevoked(string indexed digitalId);

    modifier onlyAdmin() {
        require(msg.sender == admin, "Only admin can perform this action");
        _;
    }

    constructor() { admin = msg.sender; }

    function registerIdentity(string calldata digitalId, bytes32 identityHash) external onlyAdmin {
        require(bytes(digitalId).length > 0, "Digital ID is required");
        require(!identities[digitalId].exists, "Digital ID already registered");
        identities[digitalId] = Identity(identityHash, true, false);
        emit IdentityRegistered(digitalId, identityHash);
    }

    function identityExists(string calldata digitalId) external view returns (bool) {
        return identities[digitalId].exists;
    }

    function getIdentity(string calldata digitalId)
        external view returns (bool exists, bytes32 identityHash, bool revoked)
    {
        Identity memory item = identities[digitalId];
        return (item.exists, item.identityHash, item.revoked);
    }

    function revokeIdentity(string calldata digitalId) external onlyAdmin {
        require(identities[digitalId].exists, "Digital ID is not registered");
        require(!identities[digitalId].revoked, "Digital ID already revoked");
        identities[digitalId].revoked = true;
        emit IdentityRevoked(digitalId);
    }
}
