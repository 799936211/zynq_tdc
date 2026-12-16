/*
 * tdc_app.c - AX7010 双通道 TDC 裸机验证/驱动程序 (Vitis standalone, Zynq-7000)
 *
 * 基于 madamic/zynq_tdc 的 AXITDC v2.0 寄存器接口（与 setup/TDCserver2.c 一致）：
 *   通道 0: GPIO 0x43C00000, BRAM 0x43C10000
 *   通道 1: GPIO 0x43C20000, BRAM 0x43C30000
 *
 *   GPIO +0x0 (读): bit0 = rdy, bit1 = full
 *   GPIO +0x8 (写): bit0 = clr, bit1 = run
 *
 *   BRAM: 2048 x 64bit。低 32 位 = timestamp = coarse(24b) & fine(8b)，
 *         bit[52:42] = trigger index，其余为 0。
 *
 * 功能（JTAG ARM DCC 终端菜单；原工程未启用物理 UART）：
 *   i - 初始化并自检（两通道 clear -> rdy）
 *   r - 连续采集：run 双通道，按键产生 hit，读回时间戳并打印前 32 条
 *   h - 码密度直方图：连续采集 N 轮，统计 fine code 分布并打印 DNL/INL 摘要
 *   c - 手动 clear 双通道
 */

#include <stdio.h>
#include <stdint.h>
#include "xil_types.h"
#include "xil_printf.h"
#include "xil_io.h"
#include "sleep.h"

#define NCH        2
#define BRAM_SIZE  2048

#define CLR_BIT    0x1
#define RUN_BIT    0x2
#define RDY_BIT    0x1
#define FULL_BIT   0x2

static const uint32_t GPIO_BASE[NCH] = {0x43C00000, 0x43C20000};
static const uint32_t BRAM_BASE[NCH] = {0x43C10000, 0x43C30000};

static inline uint32_t gpio_read(int ch)            { return Xil_In32(GPIO_BASE[ch] + 0x0); }
static inline void     gpio_write(int ch, uint32_t v){ Xil_Out32(GPIO_BASE[ch] + 0x8, v); }

/* BRAM 是 64 位宽，AXI GP 口为 32 位，分两次读拼接（低 32 位在前） */
static inline uint64_t bram_read64(int ch, int addr)
{
    uint32_t lo = Xil_In32(BRAM_BASE[ch] + addr * 8);
    uint32_t hi = Xil_In32(BRAM_BASE[ch] + addr * 8 + 4);
    return ((uint64_t)hi << 32) | lo;
}

/* 带超时的状态等待，避免状态异常时菜单永久卡死。 */
static int wait_status(int ch, uint32_t mask, int set, uint32_t timeout_ms)
{
    for (uint32_t ms = 0; ms < timeout_ms; ms++) {
        if (((gpio_read(ch) & mask) != 0) == (set != 0)) return 0;
        usleep(1000);
    }
    return -1;
}

static int tdc_clear(int ch)
{
    gpio_write(ch, 0);                                  /* RUN=0 CLR=0 -> IDLE */
    if (wait_status(ch, RDY_BIT, 1, 1000) != 0) return -1;
    gpio_write(ch, CLR_BIT);                            /* CLR=1 -> CLEAR */
    if (wait_status(ch, RDY_BIT, 0, 1000) != 0) return -1;
    gpio_write(ch, 0);                                  /* CLR=0 -> 完成 */
    if (wait_status(ch, RDY_BIT, 1, 1000) != 0) return -1;
    return 0;
}

static int tdc_init(void)
{
    int result = 0;
    for (int ch = 0; ch < NCH; ch++) {
        if (tdc_clear(ch) != 0) {
            xil_printf("ch%d: ERROR clear timeout\r\n", ch);
            result = -1;
            continue;
        }
        xil_printf("ch%d: rdy=%d full=%d\r\n", ch,
                   gpio_read(ch) & RDY_BIT, (gpio_read(ch) >> 1) & 1);
    }
    return result;
}

/* 读取一路通道的全部非零时间戳，返回条数 */
static int tdc_read(int ch, uint64_t *buf, int max)
{
    int n = 0;
    for (int a = 0; a < BRAM_SIZE && n < max; a++) {
        uint64_t w = bram_read64(ch, a);
        if (w == 0) break;                              /* 0 = 空槽 */
        buf[n++] = w;
    }
    return n;
}

static void do_run(void)
{
    static uint64_t buf[BRAM_SIZE];
    if (tdc_clear(0) != 0 || tdc_clear(1) != 0) {
        xil_printf("采集取消：TDC clear 超时\r\n");
        return;
    }
    gpio_write(0, RUN_BIT);
    gpio_write(1, RUN_BIT);
    xil_printf("采集 5 秒：请反复按 KEY1 / KEY2 ...\r\n");
    sleep(5);
    gpio_write(0, 0); gpio_write(1, 0);

    for (int ch = 0; ch < NCH; ch++) {
        int n = tdc_read(ch, buf, BRAM_SIZE);
        xil_printf("ch%d: %d 个时间戳\r\n", ch, n);
        int show = n > 32 ? 32 : n;
        for (int i = 0; i < show; i++) {
            uint32_t ts = (uint32_t)(buf[i] & 0xFFFFFFFFu);
            xil_printf("  [%3d] coarse=%u fine=%u\r\n", i,
                       ts >> 8, ts & 0xFF);
        }
        if (n == 0) xil_printf("  （无数据：检查按键/引脚/run 状态）\r\n");
    }
}

static void do_histogram(void)
{
    static uint64_t buf[BRAM_SIZE];
    static uint32_t hist[NCH][256];
    const int rounds = 10;

    for (int ch = 0; ch < NCH; ch++)
        for (int i = 0; i < 256; i++) hist[ch][i] = 0;

    for (int ch = 0; ch < NCH; ch++) gpio_write(ch, RUN_BIT);

    for (int r = 0; r < rounds; r++) {
        for (int ch = 0; ch < NCH; ch++) {
            /* 等缓冲写满；无输入时 5 秒超时并安全退出。 */
            if (wait_status(ch, FULL_BIT, 1, 5000) != 0) {
                xil_printf("ch%d: 等待 full 超时，直方图取消\r\n", ch);
                gpio_write(0, 0); gpio_write(1, 0);
                return;
            }
            gpio_write(ch, 0);
            int n = tdc_read(ch, buf, BRAM_SIZE);
            for (int i = 0; i < n; i++)
                hist[ch][(uint32_t)(buf[i] & 0xFF)]++;
            tdc_clear(ch);
            gpio_write(ch, RUN_BIT);
        }
        xil_printf("round %d/%d 完成\r\n", r + 1, rounds);
    }
    for (int ch = 0; ch < NCH; ch++) gpio_write(ch, 0);

    for (int ch = 0; ch < NCH; ch++) {
        uint32_t total = 0, used = 0;
        for (int i = 0; i < 256; i++) {
            total += hist[ch][i];
            if (hist[ch][i]) used++;
        }
        xil_printf("ch%d: 总样本 %u，使用 bin 数 %u\r\n", ch, total, used);
        for (int i = 0; i < 192; i++)
            xil_printf("BIN %d %u\r\n", i, hist[ch][i]);
    }
    xil_printf("（把 BIN 行贴给 code_density.py 或直接做码密度分析）\r\n");
}

int main(void)
{
    xil_printf("\r\n*** AX7010 TDC bare-metal app ***\r\n");
    xil_printf("菜单: i=自检 r=采集 h=直方图 c=clear\r\n");
    tdc_init();

    while (1) {
        char c = inbyte();
        switch (c) {
        case 'i': tdc_init();  break;
        case 'r': do_run();    break;
        case 'h': do_histogram(); break;
        case 'c': tdc_clear(0); tdc_clear(1); xil_printf("cleared\r\n"); break;
        default:  xil_printf("?\r\n"); break;
        }
        xil_printf("菜单: i=自检 r=采集 h=直方图 c=clear\r\n");
    }
    return 0;
}
