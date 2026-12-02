package invoice;

import java.util.ArrayList;
import java.util.List;
import java.util.Optional;

/** 发票仓储：示例中为内存列表。 */
public final class InvoiceRepository {

    private final List<Invoice> invoices = new ArrayList<>();

    public void save(Invoice invoice) {
        invoices.add(invoice);
    }

    public Optional<Invoice> findByOrder(String orderId) {
        return invoices.stream().filter(invoice -> invoice.orderId().equals(orderId)).findFirst();
    }

    public List<Invoice> all() {
        return List.copyOf(invoices);
    }
}
