#ifndef ARBOR_STUB_ZEPHYR_LOGGING_LOG_H
#define ARBOR_STUB_ZEPHYR_LOGGING_LOG_H
#define LOG_LEVEL_DBG 4
#define LOG_MODULE_REGISTER(...) extern int arbor_stub_log_dummy
#define LOG_ERR(...) ((void)0)
#define LOG_INF(...) ((void)0)
#endif
