package shared;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.Currency;

/** 金额值对象：统一币种与舍入口径，避免各模块自行计算。 */
public record Money(BigDecimal amount, Currency currency) {

    public static Money of(String amount, Currency currency) {
        return new Money(new BigDecimal(amount).setScale(2, RoundingMode.HALF_EVEN), currency);
    }

    public Money add(Money other) {
        requireSameCurrency(other);
        return new Money(amount.add(other.amount), currency);
    }

    public Money negate() {
        return new Money(amount.negate(), currency);
    }

    private void requireSameCurrency(Money other) {
        if (!currency.equals(other.currency)) {
            throw new IllegalArgumentException("currency mismatch: " + currency + " vs " + other.currency);
        }
    }
}
