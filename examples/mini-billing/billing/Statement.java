package billing;

import shared.ClockHolder;
import shared.Money;
import invoice.Invoice;
import ledger.Balance;

/** 对账单：把一段时间内的发票与余额汇总成账单。
 *
 * 这个文件故意包含若干「看起来像依赖」的文本，用来验证提取器不会被注释、
 * 字符串或文本块里的 import 字样骗到。
 */
public final class Statement {

    // import ledger.Ledger;            <- 注释里的假 import，不算依赖
    /* import invoice.InvoiceRepository; <- 块注释，同样不算 */

    private static final String HELP = "import ledger.JournalEntry; // 这只是帮助文本";

    private static final String SAMPLE = """
            package billing;
            import invoice.InvoicePolicy;
            """;

    public String render(java.util.List<Invoice> invoices, Balance opening) {
        StringBuilder builder = new StringBuilder();
        builder.append("opened at ").append(ClockHolder.now()).append('\n');
        builder.append("opening balance ").append(opening.net()).append('\n');
        Money total = Money.of("0", opening.net().currency());
        for (Invoice invoice : invoices) {
            builder.append(invoice.number()).append(' ').append(invoice.amount()).append('\n');
            total = total.add(invoice.amount());
        }
        return builder.append("total ").append(total).toString();
    }
}
