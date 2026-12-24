#pragma once

#include <mbedtls/base64.h>
#include <mbedtls/md.h>
#include <psa/crypto.h>

#include <cstddef>
#include <cstdint>
#include <cstring>
#include <string>

namespace arbor {
namespace bedroom_node {

// One P-256 key held by the PSA Crypto service as a volatile key. The raw
// 32-byte private scalar is persisted in flash (Preferences) and imported on
// boot. PSA is used because the Arduino-ESP32 SDK ships TF-PSA crypto and no
// public low-level ``mbedtls/ecdsa.h`` header.
struct EdgeIdentity {
    mbedtls_svc_key_id_t key_id = 0;
    bool ready = false;

    void init() {
        key_id = 0;
        ready = false;
    }
};

inline bool initialize_psa() {
    const psa_status_t status = psa_crypto_init();
    return status == PSA_SUCCESS;
}

inline psa_key_attributes_t edge_key_attributes(bool allow_export) {
    psa_key_attributes_t attrs = PSA_KEY_ATTRIBUTES_INIT;
    psa_set_key_type(&attrs, PSA_KEY_TYPE_ECC_KEY_PAIR(PSA_ECC_FAMILY_SECP_R1));
    psa_set_key_bits(&attrs, 256);
    psa_set_key_algorithm(&attrs, PSA_ALG_ECDSA(PSA_ALG_SHA_256));
    psa_set_key_usage_flags(&attrs,
                            allow_export ? (PSA_KEY_USAGE_SIGN_HASH | PSA_KEY_USAGE_EXPORT)
                                         : PSA_KEY_USAGE_SIGN_HASH);
    return attrs;
}

// Generates a fresh P-256 key and exports its 32-byte private scalar so the
// caller can store it in flash.
inline bool edge_identity_generate(unsigned char raw_private_out[32]) {
    if (raw_private_out == nullptr || !initialize_psa()) {
        return false;
    }
    psa_key_attributes_t attrs = edge_key_attributes(true);
    mbedtls_svc_key_id_t key = 0;
    psa_status_t status = psa_generate_key(&attrs, &key);
    if (status != PSA_SUCCESS) {
        return false;
    }
    size_t raw_len = 0;
    status = psa_export_key(key, raw_private_out, 32, &raw_len);
    psa_destroy_key(key);
    return status == PSA_SUCCESS && raw_len == 32;
}

// Imports the stored 32-byte private scalar into a volatile PSA key.
inline bool edge_identity_ensure(EdgeIdentity& identity, const unsigned char* raw_private,
                                 size_t raw_len) {
    if (identity.ready) {
        return true;
    }
    if (raw_private == nullptr || raw_len != 32 || !initialize_psa()) {
        return false;
    }
    psa_key_attributes_t attrs = edge_key_attributes(false);
    mbedtls_svc_key_id_t key = 0;
    const psa_status_t status = psa_import_key(&attrs, raw_private, raw_len, &key);
    if (status != PSA_SUCCESS) {
        return false;
    }
    identity.key_id = key;
    identity.ready = true;
    return true;
}

inline size_t big_integer_minimal(const unsigned char* bytes, size_t length,
                                  unsigned char* out) {
    size_t first = 0;
    while (first + 1 < length && bytes[first] == 0x00) {
        ++first;
    }
    const size_t significant = length - first;
    const bool needs_leading_zero = (bytes[first] & 0x80) != 0;
    if (needs_leading_zero) {
        out[0] = 0x00;
        std::memcpy(out + 1, bytes + first, significant);
        return significant + 1;
    }
    std::memcpy(out, bytes + first, significant);
    return significant;
}

// Converts the PSA r||s ECDSA encoding into the DER SEQUENCE that the gateway
// verifier expects.
inline bool ecdsa_der_encode(const unsigned char* raw_signature, unsigned char* der,
                             size_t* der_len) {
    unsigned char r_int[33];
    unsigned char s_int[33];
    const size_t r_len = big_integer_minimal(raw_signature, 32, r_int);
    const size_t s_len = big_integer_minimal(raw_signature + 32, 32, s_int);
    const size_t content_len = 2 + r_len + 2 + s_len;
    if (content_len > 70) {
        return false;
    }
    der[0] = 0x30;
    der[1] = static_cast<unsigned char>(content_len);
    der[2] = 0x02;
    der[3] = static_cast<unsigned char>(r_len);
    std::memcpy(der + 4, r_int, r_len);
    der[4 + r_len] = 0x02;
    der[5 + r_len] = static_cast<unsigned char>(s_len);
    std::memcpy(der + 6 + r_len, s_int, s_len);
    *der_len = 6 + r_len + s_len;
    return true;
}

// Derived public key in DER SubjectPublicKeyInfo form, then PEM text. This is
// what the team copies into device_registry.json as public_key_pem.
inline bool edge_identity_public_pem(EdgeIdentity& identity, unsigned char* out_pem,
                                     size_t out_pem_size) {
    if (!identity.ready || out_pem == nullptr || out_pem_size < 256) {
        return false;
    }
    unsigned char public_point[65];
    size_t public_len = 0;
    if (psa_export_public_key(identity.key_id, public_point, sizeof(public_point),
                              &public_len) != PSA_SUCCESS ||
        public_len != sizeof(public_point)) {
        return false;
    }

    // SEQUENCE (SubjectPublicKeyInfo) {
    //   SEQUENCE { OID ecPublicKey 1.2.840.10045.2.1,
    //              OID prime256v1 1.2.840.10045.3.1.7 },
    //   BIT STRING { 0x00, uncompressed point }
    // }
    unsigned char der[91];
    der[0] = 0x30;
    der[1] = 0x59;
    der[2] = 0x30;
    der[3] = 0x13;
    der[4] = 0x06;
    der[5] = 0x07;
    der[6] = 0x2A;
    der[7] = 0x86;
    der[8] = 0x48;
    der[9] = 0xCE;
    der[10] = 0x3D;
    der[11] = 0x02;
    der[12] = 0x01;
    der[13] = 0x06;
    der[14] = 0x08;
    der[15] = 0x2A;
    der[16] = 0x86;
    der[17] = 0x48;
    der[18] = 0xCE;
    der[19] = 0x3D;
    der[20] = 0x03;
    der[21] = 0x01;
    der[22] = 0x07;
    der[23] = 0x03;
    der[24] = 0x42;
    der[25] = 0x00;
    std::memcpy(der + 26, public_point, sizeof(public_point));

    size_t b64_len = 0;
    if (mbedtls_base64_encode(out_pem, out_pem_size, &b64_len, der, sizeof(der)) != 0) {
        return false;
    }
    std::string pem;
    pem += "-----BEGIN PUBLIC KEY-----\n";
    for (size_t pos = 0; pos < b64_len; pos += 64) {
        const size_t chunk = (b64_len - pos) < 64 ? (b64_len - pos) : 64;
        pem.append(reinterpret_cast<const char*>(out_pem) + pos, chunk);
        pem += '\n';
    }
    pem += "-----END PUBLIC KEY-----\n";
    if (pem.size() + 1 > out_pem_size) {
        return false;
    }
    std::memcpy(out_pem, pem.data(), pem.size() + 1);
    return true;
}

// Builds SHA-256(SHA-256(message)), signs it with ECDSA P-256 via PSA, and
// Base64-encodes the DER signature. This matches the gateway's verify path.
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

    unsigned char raw_signature[64];
    size_t raw_len = 0;
    if (psa_sign_hash(identity.key_id, PSA_ALG_ECDSA(PSA_ALG_SHA_256), digest, sizeof(digest),
                      raw_signature, sizeof(raw_signature), &raw_len) != PSA_SUCCESS ||
        raw_len != sizeof(raw_signature)) {
        return false;
    }

    unsigned char der[72];
    size_t der_len = 0;
    if (!ecdsa_der_encode(raw_signature, der, &der_len)) {
        return false;
    }
    const size_t b64_size = ((der_len + 2) / 3) * 4 + 1;
    std::string b64(b64_size, '\0');
    size_t b64_len = 0;
    if (mbedtls_base64_encode(reinterpret_cast<unsigned char*>(&b64[0]), b64.size(), &b64_len,
                              der, der_len) != 0) {
        return false;
    }
    b64.resize(b64_len);
    signature_b64 = b64;
    return true;
}

}  // namespace bedroom_node
}  // namespace arbor
