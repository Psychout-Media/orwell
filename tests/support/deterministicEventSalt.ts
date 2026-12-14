/**
 * ORW-1624: the per-game salt of the opaque outward event ids is random in production (saved in the snapshot, never derived from the seed). Tests that compare two snapshots, or hash one, across
 * runs need it fixed: this names a fixed one for every test file (it only sets an env var; it imports nothing, so it cannot change module load order). The salt test clears it.
 */
process.env.ORWELL_TEST_EVENT_SALT = "test-event-salt";
