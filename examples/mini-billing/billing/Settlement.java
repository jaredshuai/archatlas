package billing;

import shared.Sequence;

/** 结算结果。 */
public record Settlement(invoice.Invoice invoice, ledger.JournalEntry receivable, String reference) {

    public Settlement(invoice.Invoice invoice, ledger.JournalEntry receivable) {
        this(invoice, receivable, new Sequence().next("STL"));
    }
}
