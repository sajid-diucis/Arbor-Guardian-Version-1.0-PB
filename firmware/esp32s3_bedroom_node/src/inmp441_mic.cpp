#include "inmp441_mic.h"

#include <esp_idf_version.h>
#include <freertos/FreeRTOS.h>

#if ESP_IDF_VERSION_MAJOR >= 5
#include <driver/i2s_std.h>
#else
#include <driver/i2s.h>
#endif

namespace arbor {
namespace bedroom_node {

#if ESP_IDF_VERSION_MAJOR >= 5

namespace {
i2s_chan_handle_t g_rx_channel = nullptr;
}  // namespace

bool inmp441_i2s_begin(int sck_pin, int ws_pin, int sd_pin) {
    i2s_chan_config_t channel_config =
        I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);
    channel_config.dma_desc_num = 4;
    channel_config.dma_frame_num = 256;
    if (i2s_new_channel(&channel_config, nullptr, &g_rx_channel) != ESP_OK) {
        return false;
    }

    i2s_std_config_t std_config = {};
    std_config.clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(16000);
    // INMP441 L/R is tied to GND, so the sample lands in the left slot.
    std_config.slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_32BIT,
                                                              I2S_SLOT_MODE_MONO);
    std_config.slot_cfg.slot_mask = I2S_STD_SLOT_LEFT;
    std_config.gpio_cfg.mclk = I2S_GPIO_UNUSED;
    std_config.gpio_cfg.bclk = static_cast<gpio_num_t>(sck_pin);
    std_config.gpio_cfg.ws = static_cast<gpio_num_t>(ws_pin);
    std_config.gpio_cfg.dout = I2S_GPIO_UNUSED;
    std_config.gpio_cfg.din = static_cast<gpio_num_t>(sd_pin);
    std_config.gpio_cfg.invert_flags.mclk_inv = false;
    std_config.gpio_cfg.invert_flags.bclk_inv = false;
    std_config.gpio_cfg.invert_flags.ws_inv = false;

    if (i2s_channel_init_std_mode(g_rx_channel, &std_config) != ESP_OK) {
        return false;
    }
    return i2s_channel_enable(g_rx_channel) == ESP_OK;
}

bool inmp441_i2s_read(int16_t* out, std::size_t max_samples, std::size_t* read_count) {
    if (out == nullptr || read_count == nullptr || max_samples == 0 ||
        g_rx_channel == nullptr) {
        return false;
    }
    *read_count = 0;

    constexpr std::size_t kRawChunk = 256;
    int32_t raw[kRawChunk] = {0};
    const std::size_t want = max_samples < kRawChunk ? max_samples : kRawChunk;
    std::size_t bytes_read = 0;
    if (i2s_channel_read(g_rx_channel, raw, want * sizeof(int32_t), &bytes_read,
                         pdMS_TO_TICKS(20)) != ESP_OK) {
        return false;
    }

    const std::size_t got = bytes_read / sizeof(int32_t);
    for (std::size_t i = 0; i < got; ++i) {
        // INMP441 emits 24-bit samples MSB-aligned in the 32-bit slot; the top
        // 16 bits are the kept PCM precision.
        out[i] = static_cast<int16_t>(raw[i] >> 16);
        raw[i] = 0;
    }
    *read_count = got;
    return true;
}

#else

bool inmp441_i2s_begin(int sck_pin, int ws_pin, int sd_pin) {
    i2s_config_t config = {};
    config.mode = static_cast<i2s_mode_t>(I2S_MODE_MASTER | I2S_MODE_RX);
    config.sample_rate = 16000;
    config.bits_per_sample = I2S_BITS_PER_SAMPLE_32BIT;
    // INMP441 L/R is tied to GND, so the sample lands in the left slot.
    config.channel_format = I2S_CHANNEL_FMT_ONLY_LEFT;
    config.communication_format = I2S_COMM_FORMAT_STAND_I2S;
    config.intr_alloc_flags = ESP_INTR_FLAG_LEVEL1;
    config.dma_buf_count = 4;
    config.dma_buf_len = 256;
    config.use_apll = false;
    config.tx_desc_auto_clear = false;
    config.fixed_mclk = 0;

    if (i2s_driver_install(I2S_NUM_0, &config, 0, nullptr) != ESP_OK) {
        return false;
    }

    i2s_pin_config_t pins = {};
    pins.mck_io_num = I2S_PIN_NO_CHANGE;
    pins.bck_io_num = sck_pin;
    pins.ws_io_num = ws_pin;
    pins.data_out_num = I2S_PIN_NO_CHANGE;
    pins.data_in_num = sd_pin;
    if (i2s_set_pin(I2S_NUM_0, &pins) != ESP_OK) {
        return false;
    }
    return i2s_zero_dma_buffer(I2S_NUM_0) == ESP_OK;
}

bool inmp441_i2s_read(int16_t* out, std::size_t max_samples, std::size_t* read_count) {
    if (out == nullptr || read_count == nullptr || max_samples == 0) {
        return false;
    }
    *read_count = 0;

    constexpr std::size_t kRawChunk = 256;
    int32_t raw[kRawChunk] = {0};
    const std::size_t want = max_samples < kRawChunk ? max_samples : kRawChunk;
    std::size_t bytes_read = 0;
    if (i2s_read(I2S_NUM_0, raw, want * sizeof(int32_t), &bytes_read,
                 pdMS_TO_TICKS(20)) != ESP_OK) {
        return false;
    }

    const std::size_t got = bytes_read / sizeof(int32_t);
    for (std::size_t i = 0; i < got; ++i) {
        // INMP441 emits 24-bit samples MSB-aligned in the 32-bit slot; the top
        // 16 bits are the kept PCM precision.
        out[i] = static_cast<int16_t>(raw[i] >> 16);
        raw[i] = 0;
    }
    *read_count = got;
    return true;
}

#endif

}  // namespace bedroom_node
}  // namespace arbor
