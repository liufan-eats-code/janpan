// [R17-NOVA] 链接垫片: 4.9 Reno 树被引用但无实现体的 OPPO 定制符号
#include <linux/kernel.h>
#include <linux/module.h>
#include <linux/string.h>

/* drivers/usb/dwc3/dwc3-msm.c  VENDOR_EDIT OTG switch (OPPO charger 侧实现) */
void otg_enable_id_value(void) { }
EXPORT_SYMBOL(otg_enable_id_value);
void otg_disable_id_value(void) { }
EXPORT_SYMBOL(otg_disable_id_value);
int oplus_ccdetect_support_check(void) { return 0; }
EXPORT_SYMBOL(oplus_ccdetect_support_check);

/* drivers/soc/qcom/peripheral-loader.c  OPLUS_FEATURE_MM_FEEDBACK */
int upload_mm_fb_kevent_to_atlas_limit(unsigned int event_id, unsigned char *payload, int limit_ms)
{
	return 0;
}
EXPORT_SYMBOL(upload_mm_fb_kevent_to_atlas_limit);

/* drivers/soc/qcom/pil-q6v5-mss.c  OPLUS_FEATURE_MODEM_MINIDUMP */
static char mdmreason_buf[128];
void mdmreason_set(char *buf)
{
	if (buf) {
		strlcpy(mdmreason_buf, buf, sizeof(mdmreason_buf));
		pr_info("oppo: mdmreason_set: %s\n", mdmreason_buf);
	}
}
EXPORT_SYMBOL(mdmreason_set);
