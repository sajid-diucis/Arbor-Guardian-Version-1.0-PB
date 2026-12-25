#include "telemetry_message.h"

#include <cstdio>
#include <cstring>

namespace arbor {
namespace bedroom_node {

namespace {

void append_json_string(std::string& out, const char* value) {
    out.push_back('"');
    for (const char* cursor = value; *cursor != '\0'; ++cursor) {
        const char ch = *cursor;
        if (ch == '"' || ch == '\\') {
            out.push_back('\\');
        }
        out.push_back(ch);
    }
    out.push_back('"');
}

void append_comma(std::string& out) { out.push_back(','); }

void append_key(std::string& out, const char* key) {
    append_json_string(out, key);
    out.push_back(':');
}

void append_null(std::string& out) { out += "null"; }

void append_bool(std::string& out, bool value) { out += value ? "true" : "false"; }

void append_string_value(std::string& out, const std::string& value) {
    append_json_string(out, value.c_str());
}

void append_one_decimal(std::string& out, float value) {
    char buffer[32];
    std::snprintf(buffer, sizeof(buffer), "%.1f", value);
    out += buffer;
}

}  // namespace

std::string format_one_decimal(float value) {
    char buffer[32];
    std::snprintf(buffer, sizeof(buffer), "%.1f", value);
    return std::string(buffer);
}

std::string build_canonical_json(const TelemetryMessage& message) {
    std::string out;
    out.reserve(128);
    out.push_back('{');

    append_key(out, "bed_present");
    if (message.bed_present.has_value()) {
        append_bool(out, *message.bed_present);
    } else {
        append_null(out);
    }
    append_comma(out);

    append_key(out, "device_id");
    append_string_value(out, message.device_id);
    append_comma(out);

    append_key(out, "humidity_pct");
    if (message.humidity_pct.has_value()) {
        append_one_decimal(out, *message.humidity_pct);
    } else {
        append_null(out);
    }
    append_comma(out);

    append_key(out, "patient_id");
    append_string_value(out, message.patient_id);
    append_comma(out);

    append_key(out, "privacy_paused");
    append_bool(out, message.privacy_paused);
    append_comma(out);

    append_key(out, "restlessness_idx");
    if (message.restlessness_idx.has_value()) {
        append_one_decimal(out, *message.restlessness_idx);
    } else {
        append_null(out);
    }
    append_comma(out);

    append_key(out, "seq_no");
    out += std::to_string(message.seq_no);
    append_comma(out);

    append_key(out, "telemetry_origin");
    append_string_value(out, message.telemetry_origin);
    append_comma(out);

    append_key(out, "temp_c");
    if (message.temp_c.has_value()) {
        append_one_decimal(out, *message.temp_c);
    } else {
        append_null(out);
    }
    append_comma(out);

    append_key(out, "tenant_id");
    append_string_value(out, message.tenant_id);

    out.push_back('}');
    return out;
}

}  // namespace bedroom_node
}  // namespace arbor
