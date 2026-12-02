package billing;

import shared.ClockHolder;
import shared.Money;
import invoice.Invoice;
import invoice.InvoicePolicy;
import invoice.InvoiceRepository;
import ledger.JournalEntry;
import ledger.Ledger;

/** 结算服务：一笔结算 = 开票 + 记账。结算域是唯一直接接触发票与总账的模块。 */
public final class BillingService {

    private final InvoicePolicy policy = new InvoicePolicy();
    private final InvoiceRepository invoices = new InvoiceRepository();
    private final Ledger ledger = new Ledger();

    public Settlement settle(String orderId, String accountId, Money amount) {
        if (!policy.shouldIssue(amount)) {
            throw new IllegalStateException("cannot settle a non-positive amount: " + amount);
        }
        java.time.Instant now = ClockHolder.now();
        Invoice invoice = Invoice.issue(orderId, amount);
        invoices.save(invoice);
        long minor = amount.amount().movePointRight(2).longValueExact();
        JournalEntry receivable = JournalEntry.debit(accountId, minor, now);
        ledger.post(accountId, "receivable", receivable);
        return new Settlement(invoice, receivable);
    }
}
