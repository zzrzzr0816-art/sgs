"""Generic area capacity and lifetimes, independent of character identities."""
ZONE_POLICY={
 'HAND':{'capacity':'UNBOUNDED_DURING_TURN','discard_check':'DISCARD_PHASE','limit':'RULE_QUERY_HAND_LIMIT'},
 'EQUIPMENT':{'capacity':'ONE_PER_SLOT','expiry':'UNTIL_MOVED_OR_DEATH'},
 'JUDGE':{'capacity':'NO_FIXED_TOTAL','restriction':'NO_DUPLICATE_DELAYED_NAME',
          'resolve_phase':'JUDGE','order':'LAST_PLACED_FIRST','if_phase_skipped':'KEEP_UNRESOLVED'},
 'SPECIAL_ZONE':{'capacity':'SKILL_DEFINED','expiry':'SKILL_DEFINED','on_owner_death':'DISCARD'},
 'PROCESSING':{'capacity':'UNBOUNDED','expiry':'SOURCE_RESOLUTION_END','turn_end_fallback':'DISCARD_ONLY_WHEN_NO_PENDING_RESOLUTION'},
 'TABLE':{'capacity':'UNBOUNDED','expiry':'SOURCE_RESOLUTION_END','turn_end_fallback':'DISCARD_ONLY_WHEN_NO_PENDING_RESOLUTION'},
 'DRAW_PILE':{'expiry':'PERSISTENT'},'DISCARD_PILE':{'expiry':'PERSISTENT_UNTIL_RESHUFFLE'},
 'OUT_OF_GAME':{'expiry':'RULE_DEFINED','turn_end_cleanup':False}}
