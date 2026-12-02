package invoice;

import shared.Money;

/** 发票开具规则：零金额不开票，负数金额走红冲。 */
public final class InvoicePolicy {

    public boolean shouldIssue(Money amount) {
        return amount.amount().signum() > 0;
    }

    public boolean isCreditNote(Money amount) {
        return amount.amount().signum() < 0;
    }
}
