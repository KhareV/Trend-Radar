# P18 requirement coverage — canonical acceptance matrix to executable tests

All tests are under `backend/tests/` (suffix `_p18.py`) unless noted. "adv" = `test_candidates_adversarial_p18.py` (the REAL search/selection/locked-test code on archive-free synthetic panels); "life" = `test_candidates_lifecycle_p18.py` (real P15 archive + P16 registry); "hard" = `test_candidates_hardening_p18.py`.

| Required scenario | Executable evidence |
| --- | --- |
| Random / no-predictive-signal data must not produce false adoption | adv `test_no_predictive_signal_never_produces_a_false_adoption` (60 worlds); `tools/p18_calibration.py` null cells (400 worlds each, Wilson bounds in `calibration.json`); hard persistent-null tests |
| Deliberately leaked scaling is caught | adv `test_a_deliberately_leaked_scaling_is_caught_by_the_training_only_refit_oracle`; models `test_a_deliberately_leaked_scaling_is_detected_by_the_refit_oracle`, `test_fit_uses_only_the_rows_it_is_given_and_never_refits_on_predict` |
| Time-shuffled labels as a negative control | adv `test_time_shuffled_labels_behave_as_a_negative_control` (signal world, labels circularly shifted: 0 adoptions); evaluation `test_time_shift_control_*`, `test_a_persistent_association_that_survives_time_shifts_cannot_be_adopted` |
| Missingness correlated with sector | adv `test_missingness_linked_to_a_sector_creates_no_false_confidence_and_is_flagged`; panel `test_missingness_concentrated_in_a_sector_is_flagged_by_the_diagnostics` |
| Small sector / single-member cohort | adv `test_small_and_single_member_sectors_are_suppressed_not_pooled`; numeric `test_sector_relative_suppression_reasons` |
| Tied ranks | numeric `test_tied_ranks_are_averaged_and_order_independent`; adv `test_tied_factor_values_are_handled_deterministically` |
| Market regime change | adv `test_a_market_regime_change_neither_adopts_noise_nor_breaks_regime_candidates`; calibration cell `null_regime_shift`; models regime threshold tests; panel volatility oracle |
| Multiple hyperparameter trials | adv `test_every_attempted_configuration_is_recorded_and_the_whole_family_is_charged`, `test_a_search_budget_smaller_than_the_grid_is_refused_at_registration`; evaluation `test_selection_null_charges_the_whole_trial_family`; life sibling charge assertion |
| Alternative feature and return windows | adv `test_alternative_return_windows_run_and_share_one_registered_search_budget`; diagnostics `window_sensitivity` / `outlier_sensitivity` asserted in life (selection diagnostics) |
| Candidate unavailable after drift (and recovery) | life `test_drift_disables_the_model_and_clean_runs_recover_it`; hard `test_recovery_needs_consecutive_clean_runs`; life `test_operational_state_machine_priority_and_recovery_rule` |
| P17 absent, non-event path still runs | contracts `test_core_pipeline_needs_neither_p17_nor_p19_nor_any_contextual_dataset`; `test_the_core_non_event_pipeline_never_imports_event_ai_or_relationship_code` (subprocess) |
| Event-conditioned blocked without P17 acceptance | contracts `test_event_conditioned_candidates_hard_fail_without_p17_acceptance_and_the_rights_gate`; hard register-strictness and mixed-archive tests |
| Relationship-conditioned blocked without P13/P17 and rights | contracts `test_relationship_conditioned_candidates_stay_blocked_...` |
| Model-version identity pinning | life `test_model_identity_pins_spec_lock_dataset_and_parameters`, `test_registration_is_idempotent_and_identity_is_content_addressed` |
| Deterministic model rehydration | models `test_artifact_roundtrip_is_bit_identical_and_tampering_is_refused`; life `test_the_artifact_is_sealed_rehydrates_deterministically_and_tampering_is_caught`, `test_the_sealed_artifact_is_reproducible_by_refitting_the_registered_trial` |
| Repeated inference with identical manifests | life `test_repeated_inference_with_identical_manifests_is_bit_identical` |
| Model artifact tampering | models tamper cases; life forged/rehashed artifact and TEST-record cases |
| Future-aware global scaling attempt | models `test_features_of_a_date_use_only_that_dates_cross_section`; adv leak oracle |
| Later sector classifications | panel `test_a_classification_learned_after_the_cutoff_is_ignored` |
| PIT archive backfill | pit `test_a_price_revision_archived_later_changes_outcomes_but_never_the_inputs_known_at_the_cutoff` |
| Corporate-action vintage changes | panel `test_corporate_action_effect_is_reported_not_hidden`; diagnostics `corporate_action_sensitivity` |
| Rights revocation during inference / result export / shadow | life `test_rights_revoked_while_inference_or_export_runs_withholds_the_result`, `test_rights_revoked_mid_shadow_run_persists_nothing_derived_from_restricted_data`, `test_a_withheld_model_view_discloses_no_identity_validation_or_history` |
| Locked OOS exposure from a different experiment | life `test_alternate_split_cannot_reveal_the_locked_window_of_another_study`, `test_an_identical_window_repackaged_study_is_refused_at_test_time`, `test_a_p16_experiment_cannot_use_the_window_a_p18_lock_reserved`; P17 acceptance regressions for the reverse direction |
| Training / validation / test overlap | adv `test_training_validation_and_test_windows_never_overlap_and_labels_are_purged`, `test_training_never_reaches_the_locked_window_labels` |
| Out-of-sample retuning attempts | life `test_after_selection_the_search_is_closed_and_the_test_is_single_use`; sibling charge; registry order violations |
| Undefined metrics and insufficient samples | evaluation inadequate-sample BLOCKED tests; adv `test_insufficient_samples_block_instead_of_passing`; numeric degenerate inputs |
| Strong baseline outperforming the complex candidate | evaluation `test_strong_baseline_outperforming_the_candidate_is_rejected`; adv `test_a_complex_candidate_that_does_not_beat_the_strong_baseline_is_rejected_without_a_test`; pit `test_a_candidate_the_strong_baseline_beats_is_rejected_and_the_locked_window_stays_untouched` |
| Candidate rejection without production score changes | pit rejection test (production block unchanged, model list empty); contracts `test_nothing_outside_the_experimental_namespace_imports_candidate_code_and_legacy_v1_is_frozen`, `test_p18_never_writes_or_ranks_production_scores` |
| Kill-switch operation | life `test_kill_switch_stops_inference_but_leaves_accepted_research_intact`, `test_global_kill_environment_disables_every_model`, `test_http_surface_serves_the_lifecycle_and_enforces_the_kill_switch` |
| Model drift and recovery | life drift test + ops log integrity tests (`test_the_ops_log_is_append_only_hash_chained_and_truncation_is_detected`, hard two-process, missing checkpoint, replaced event) |
| No `legacy_v1` scoring changes | contracts frozen-source check (`verify_legacy_source`), import isolation test; full backend (P04 goldens) |
| Frontend states (live, empty, stale, partial, offline, rights-denied, API error, invalidated, blocked, killed, drift-disabled, withheld) | `frontend/tests/v2-candidates-browser/p18-candidates.spec.ts` (46 cases, axe at 390/768/1024/1440, keyboard, focus trap), unit parser/static specs, `p18-candidates-live.spec.ts` (real FastAPI) |
| Feature flag off exposes nothing | contracts `test_disabled_p18_denies_every_route_before_touching_data`; `frontend/tests/prod-flagoff` (real 404, no nav link, no requests) |
