package invoice;

import shared.ClockHolder;
import shared.Money;
import shared.Sequence;

/** 发票：一张发票对应一个订单的应开金额。 */
public record Invoice(String number, String orderId, Money amount, java.time.Instant issuedAt) {

    public static Invoice issue(String orderId, Money amount) {
        String number = new Sequence().next("INV");
        return new Invoice(number, orderId, amount, ClockHolder.now());
    }
}
