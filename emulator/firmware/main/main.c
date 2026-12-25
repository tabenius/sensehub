/* Slow clocked baseband loopback fixture, not the Arduino SenseHub firmware. */
#include "driver/gpio.h"
#include "esp_err.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

void app_main(void)
{
    const gpio_config_t input = {
        .pin_bit_mask = (1ULL << 18) | (1ULL << 23),
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_DISABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type = GPIO_INTR_DISABLE,
    };
    const gpio_config_t output = {
        .pin_bit_mask = (1ULL << 19) | (1ULL << 22),
        .mode = GPIO_MODE_OUTPUT,
        .pull_up_en = GPIO_PULLUP_DISABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type = GPIO_INTR_DISABLE,
    };
    ESP_ERROR_CHECK(gpio_config(&input));
    ESP_ERROR_CHECK(gpio_config(&output));
    ESP_ERROR_CHECK(gpio_set_level(GPIO_NUM_19, 0));
    ESP_ERROR_CHECK(gpio_set_level(GPIO_NUM_22, 0));
    while (1) {
        /* Data before clock: receiver samples output data on rising GPIO22. */
        ESP_ERROR_CHECK(gpio_set_level(GPIO_NUM_19, gpio_get_level(GPIO_NUM_18)));
        ESP_ERROR_CHECK(gpio_set_level(GPIO_NUM_22, gpio_get_level(GPIO_NUM_23)));
        vTaskDelay(1);
    }
}
