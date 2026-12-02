package ledger;

import shared.Money;

/** 账户余额快照：借方为正、贷方为负。 */
public record Balance(String accountId, Money debit, Money credit) {

    public Money net() {
        return debit.add(credit.negate());
    }
}
