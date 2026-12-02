package ledger;

/** 记账凭证：描述一次对账户的借贷动作。
 *
 * 示例中直接使用 java.time.Instant，不依赖公共模块：这样 ledger -> shared 这条边
 * 只由 Balance.java 支撑，便于受控变更测试精确地删除它。
 */
public record JournalEntry(String id, String accountId, long amountMinor, EntryType type, java.time.Instant postedAt) {

    public enum EntryType { DEBIT, CREDIT }

    public static JournalEntry debit(String accountId, long amountMinor, java.time.Instant at) {
        return new JournalEntry("JE-" + at.toEpochMilli(), accountId, amountMinor, EntryType.DEBIT, at);
    }

    public static JournalEntry credit(String accountId, long amountMinor, java.time.Instant at) {
        return new JournalEntry("JE-" + at.toEpochMilli(), accountId, amountMinor, EntryType.CREDIT, at);
    }
}
