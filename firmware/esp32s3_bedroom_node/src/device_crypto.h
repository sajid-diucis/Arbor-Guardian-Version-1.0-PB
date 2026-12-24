#pragma once

#include <mbedtls/base64.h>
#include <mbedtls/ecdsa.h>
#include <mbedtls/md.h>
#include <mbedtls/pk.h>

extern "C" uint32_t esp_random(void);

#include <cstddef>
#include <cstring>
#include <string>

namespace arbor {
namespace bedroom_node {

// ESP32-S3 hardware RNG as the mbedTLS f_rng callback. No software DRBG state
// is kept, which keeps the key path short and avoids entropy-pool edge cases.
inline int edge_rng(void*, unsigned char* output, size_t length) {
    while (length >= sizeof(uint32_t)) {
        uint32_t word = esp_random();
        std::memcpy(output, &word, sizeof(word));
        output += sizeof(word);
        length -= sizeof(word);
    }
    if (length != 0) {
        uint32_t word = esp_random();
        std::memcpy(output, &word, length);
    }
    return 0;
}

struct EdgeIdentity {
    mbedtls_pk_context pk;
    bool ready = false;

    void init() {
        mbedtls_pk_init(&pk);
        ready = false;
    }
};

inline bool edge_identity_ensure(EdgeIdentity& identity, const char* stored_pem) {
    if (identity.ready) {
        return true;
    }
    if (stored_pem != nullptr && stored_pem[0] != '\0') {
        const size_t length = std::strlen(stored_pem);
        if (mbedtls_pk_parse_key(&identity.pk,
                                 reinterpret_cast<const unsigned char*>(stored_pem),
                                 length + 1, nullptr, 0) == 0) {
            identity.ready = true;
            return true;
        }
    }

    if (mbedtls_pk_setup(&identity.pk,
                         mbedtls_pk_info_from_type(MBEDTLS_PK_ECKEY)) != 0) {
        return false;
    }
    if (mbedtls_ecdsa_genkey(
            reinterpret_cast<mbedtls_ecdsa_context*>(identity.pk.pk_ctx),
            MBEDTLS_ECP_DP_SECP256R1, edge_rng, nullptr) != 0) {
        return false;
    }
    identity.ready = true;
    return true;
}

inline bool edge_identity_write_private_pem(EdgeIdentity& identity, unsigned char* out,
                                            size_t out_size) {
    return mbedtls_pk_write_key_pem(&identity.pk, out, out_size) == 0;
}

inline bool edge_identity_write_public_pem(EdgeIdentity& identity, unsigned char* out,
                                           size_t out_size) {
    return mbedtls_pk_write_pubkey_pem(&identity.pk, out, out_size) == 0;
}

// The gateway verifies over SHA-256(SHA-256(canonical message)). This function
// hashes the canonical text twice and then signs that digest with ECDSA P-256
// + SHA-256, DER-encoded, then Base64.
inline bool edge_sign_canonical(EdgeIdentity& identity, const char* message, size_t length,
                                std::string& signature_b64) {
    if (!identity.ready || message == nullptr) {
        return false;
    }
    const mbedtls_md_info_t* sha256 = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    if (sha256 == nullptr) {
        return false;
    }
    unsigned char first_hash[32];
    unsigned char digest[32];
    if (mbedtls_md(sha256, reinterpret_cast<const unsigned char*>(message), length,
                   first_hash) != 0) {
        return false;
    }
    if (mbedtls_md(sha256, first_hash, sizeof(first_hash), digest) != 0) {
        return false;
    }

    unsigned char der[72];
    size_t der_length = 0;
    if (mbedtls_pk_sign(&identity.pk, MBEDTLS_MD_SHA256, digest, sizeof(digest), der,
                        sizeof(der), &der_length, edge_rng, nullptr) != 0) {
        return false;
    }

    const size_t b64_size = ((der_length + 2) / 3) * 4 + 1;
    std::string b64(b64_size, '\0');
    size_t b64_length = 0;
    if (mbedtls_base64_encode(reinterpret_cast<unsigned char*>(&b64[0]), b64.size(),
                              &b64_length, der, der_length) != 0) {
        return false;
    }
    b64.resize(b64_length);
    signature_b64 = b64;
    return true;
}

}  // namespace bedroom_node
}  // namespace arbor
