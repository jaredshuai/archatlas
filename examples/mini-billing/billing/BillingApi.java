package billing;

import shared.Money;

/** 结算入口：校验入参后交给 BillingService。 */
public final class BillingApi {

    private final BillingService service = new BillingService();

    public Settlement charge(String orderId, String accountId, String amount, java.util.Currency currency) {
        if (orderId == null || orderId.isBlank()) {
            throw new IllegalArgumentException("orderId is required");
        }
        return service.settle(orderId, accountId, Money.of(amount, currency));
    }
}
