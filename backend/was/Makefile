PYTHON ?= ../../was_report/bin/python
REPO_ROOT ?= ../..
ROOT_PYTHON ?= ./was_report/bin/python
DJANGO_TEST_LABELS ?= accounts audit core operations qualys_admin reports stakeholders tracker
IMAGE ?= was-reporting
ENV_FILE ?= .env
OUTPUT_DIR ?= $(CURDIR)/local-output
DOCKER_HOST_USER ?= --user "$$(id -u):$$(id -g)"
TRACKER_CSV ?= $(OUTPUT_DIR)/was-daily-tracker.csv
STAKEHOLDER_CSV ?= $(OUTPUT_DIR)/was-stakeholders.csv
TEST_RECIPIENTS ?= operator@example.gov
BATCH_WORKERS ?= 30
BATCH_TEST_RECIPIENTS ?=
BATCH_RUN_ID ?=
BATCH_DAYS_BACK ?= 7
TRACKER_LOOKBACK_DAYS ?= 3
TAG ?=
DAYS_BACK ?= 7
ASSIGNEE ?=
REPORT_STATUS ?=
TRACKER_ID ?=
SENT_DATE ?=
SEND_EMAIL ?= 0
REPLAY_ID ?=
REPORT_RUN_IDS ?=
MANUAL_TRACKER_IDS ?=
TARGETS_REMOVED_TRACKER_IDS ?=
RECOVERY_CAUSE ?=
RECOVERY_CONFIRM ?=
REPORT_RUN_ID ?=
ARTIFACT ?=
RECONCILIATION_ACTION ?= inspect
RECONCILIATION_REFERENCE ?=
RECONCILIATION_CONFIRM ?=
USE_STORED_CUSTOMER_RECIPIENTS ?= 0
MISSING_REPORT_RUN_IDS ?=
REPLACEMENT_CONFIRM ?=
FORCE_REPLACE ?=
RESUME_CONFIRM ?=
RECOVERY_SEND_EMAIL ?= 0
RECOVERY_SEND_FINAL_SUMMARY ?= 0
LOG_BATCH_ID ?=
LOG_TAG ?=
LOG_LIMIT ?= 200
APPLY ?= 0
CAPACITY_RUN_ID ?=
CAPACITY_WORKLOAD_LABEL ?= capacity-trial
CAPACITY_EXPECTED_CANDIDATES ?= auto
CAPACITY_ACTION ?= start
CAPACITY_CONTINUE_RUN_ID ?=
TMUX_SESSION ?=
TMUX_LINES ?= 200
TMUX_STOP_WAIT_SECONDS ?= 60
TMUX_CLEANUP_APPLY ?= 0
TMUX_CLEANUP_ACKNOWLEDGE_FAILURES ?= 0
TMUX_CLEANUP_RETENTION_HOURS ?= 24
ORPHAN_CLEANUP_APPLY ?= 0
ORPHAN_CLEANUP_MINIMUM_AGE_HOURS ?= 12
WAS_TMUX_LAUNCH ?= 0
IMPORT_DIR ?= $(PWD)
INPUT_CSV ?=
INPUT_XLSX ?=
STAKEHOLDER_IMPORT_OUTPUT ?= $(OUTPUT_DIR)/WAS_Stakeholders_import_ready.csv
HOST_SOFTWARE_INVENTORY_DIR ?= $(OUTPUT_DIR)/host-inventory-$(shell date -u +%Y%m%dT%H%M%SZ)
HOST_SOFTWARE_SINCE ?=
HOST_SOFTWARE_BASELINE ?=


.PHONY: install test lint build menu delivery-retention-cleanup help report-help xml-help inventory admin-help mailer-help stakeholders-help special-cases stakeholder-export stakeholder-import tracker-csv tracker-import tracker-table tracker-mark-sent report-errors update-tracker update-tracker-delete-apps assignee-digests recent-scan-batch recent-scan-batch-assignee-test recent-scan-batch-test single-report manual-report recover-manual-reports recover-interrupted-batch reconcile-email-delivery logs-latest logs-summary logs-errors logs-tag host-software-capture host-software-preview host-software-apply host-software-verify host-shell-preview host-shell-install host-operator-scripts-preview host-operator-scripts-install


export APPLY BATCH_DAYS_BACK BATCH_RUN_ID BATCH_TEST_RECIPIENTS BATCH_WORKERS
export CAPACITY_ACTION CAPACITY_CONTINUE_RUN_ID CAPACITY_EXPECTED_CANDIDATES
export CAPACITY_RUN_ID CAPACITY_WORKLOAD_LABEL ENV_FILE IMAGE OUTPUT_DIR PYTHON
export RECONCILIATION_ACTION RECONCILIATION_CONFIRM RECONCILIATION_REFERENCE
export REPORT_RUN_ID USE_STORED_CUSTOMER_RECIPIENTS
export TEST_RECIPIENTS TMUX_LINES TMUX_SESSION TMUX_STOP_WAIT_SECONDS
export TMUX_CLEANUP_ACKNOWLEDGE_FAILURES TMUX_CLEANUP_APPLY
export TMUX_CLEANUP_RETENTION_HOURS
export ORPHAN_CLEANUP_APPLY ORPHAN_CLEANUP_MINIMUM_AGE_HOURS
export TRACKER_LOOKBACK_DAYS
export WAS_TMUX_LAUNCH

install:
	$(PYTHON) -m pip install -r requirements.txt
	$(PYTHON) -m pip install --no-deps -e .

test:
	cd $(REPO_ROOT) && PYTHONPATH=backend/was/src $(ROOT_PYTHON) -m unittest discover -s backend/was/tests
	$(MAKE) django-test

django-test:
	@cd $(REPO_ROOT) && \
		DJANGO_KEY="$$($(ROOT_PYTHON) -c 'import secrets; print(secrets.token_urlsafe(50))')" \
		IS_LOCAL=true \
		PYTHONPATH=backend/was/src \
		$(ROOT_PYTHON) backend/was/src/was_django_project/manage.py test $(DJANGO_TEST_LABELS)

lint:
	cd $(REPO_ROOT) && $(ROOT_PYTHON) -m flake8 \
		--extend-exclude=backend/was/src/was_reports/resources/pdf_redactor.py,backend/was/src/was_reports/resources/redact_qualys.py \
		backend/was/src/was_reports backend/was/src/was_mailer backend/was/tests

build:
	docker build -t $(IMAGE) .

menu:
	mkdir -p $(OUTPUT_DIR)
	docker run --rm -it $(DOCKER_HOST_USER) --env-file $(ENV_FILE) -v $(OUTPUT_DIR):/output -v $(IMPORT_DIR):/backend/was:ro $(IMAGE) was-menu

delivery-retention-cleanup:
	@if [ "$(APPLY)" = "1" ]; then set -- --apply; else set --; fi; \
	  docker run --rm $(DOCKER_HOST_USER) --env-file $(ENV_FILE) $(IMAGE) was-delivery-retention "$$@"

help:
	docker run --rm $(IMAGE) --help

report-help:
	docker run --rm $(IMAGE) was-reports --help

xml-help:
	docker run --rm $(IMAGE) was-export-xml --help

inventory:
	mkdir -p $(OUTPUT_DIR)
	docker run --rm $(DOCKER_HOST_USER) --env-file $(ENV_FILE) -v $(OUTPUT_DIR):/output $(IMAGE) was-inventory

host-software-capture:
	mkdir -p "$(OUTPUT_DIR)"
	python3 scripts/capture_host_packages.py --output "$(HOST_SOFTWARE_INVENTORY_DIR)" $(if $(strip $(HOST_SOFTWARE_SINCE)),--since "$(HOST_SOFTWARE_SINCE)") $(if $(strip $(HOST_SOFTWARE_BASELINE)),--baseline "$(HOST_SOFTWARE_BASELINE)")

host-software-preview:
	python3 scripts/rebuild_was_host_ubuntu24.py

host-software-apply:
	@test "$(APPLY)" = 1 || (echo 'Host software installation requires APPLY=1.' >&2; exit 2)
	python3 scripts/rebuild_was_host_ubuntu24.py --apply --acknowledge-manual-items

host-software-verify:
	python3 scripts/rebuild_was_host_ubuntu24.py --verify

host-shell-preview:
	python3 scripts/install_operator_shell.py

host-shell-install:
	@test "$(APPLY)" = 1 || (echo 'Operator shell installation requires APPLY=1.' >&2; exit 2)
	python3 scripts/install_operator_shell.py --apply

host-operator-scripts-preview:
	python3 scripts/install_operator_scripts.py

host-operator-scripts-install:
	@test "$(APPLY)" = 1 || (echo 'Operator script installation requires APPLY=1.' >&2; exit 2)
	python3 scripts/install_operator_scripts.py --apply

admin-help:
	docker run --rm $(IMAGE) was-admin --help

mailer-help:
	docker run --rm --entrypoint ./worker/was-mailer-start.sh $(IMAGE) --help

stakeholders-help:
	docker run --rm $(IMAGE) was-stakeholders --help

.PHONY: recent-scan-batch-preflight recent-scan-batch-preflight-local

.PHONY: capacity-test capacity-start capacity-continue capacity-start-over capacity-database-reset
.PHONY: _capacity-tmux-start _capacity-test-foreground capacity-status capacity-attach capacity-console capacity-stop capacity-cleanup

capacity-start:
	$(MAKE) capacity-test CAPACITY_ACTION=start

capacity-continue:
	$(MAKE) capacity-test CAPACITY_ACTION=continue

capacity-start-over:
	@test -n "$(TEST_RECIPIENTS)" -a "$(TEST_RECIPIENTS)" != 'operator@example.gov' || (echo 'Set TEST_RECIPIENTS to approved test recipients.' >&2; exit 2)
	$(MAKE) capacity-database-reset APPLY="$(APPLY)"
	@if [ "$(APPLY)" = 1 ]; then \
	  $(MAKE) capacity-test CAPACITY_ACTION=start CAPACITY_RUN_ID=; \
	else \
	  echo 'Preview only. APPLY=1 replaces test data, clears history, then starts a new load test and sends test emails.'; \
	fi

capacity-database-reset:
	@set -- --output-directory /output/capacity-database-resets; \
	case "$(APPLY)" in 0) ;; 1) mkdir -p "$(OUTPUT_DIR)"; set -- "$$@" --apply ;; \
	  *) echo 'APPLY must be 0 or 1.' >&2; exit 2 ;; esac; \
	docker run --rm $(DOCKER_HOST_USER) --env-file "$(ENV_FILE)" \
	  $(if $(filter 1,$(APPLY)),-v "$(OUTPUT_DIR):/output") \
	  --entrypoint python $(IMAGE) \
	  -m was_reports.commands.capacity_database_reset "$$@"

ifeq ($(APPLY),1)
capacity-test: _capacity-tmux-start
else
capacity-test: _capacity-test-foreground
endif

_capacity-tmux-start:
	@PYTHONPATH=src "$(PYTHON)" -m was_reports.commands.tmux_batch start \
	  --workflow capacity --working-directory "$(CURDIR)"

_capacity-test-foreground:
	@test "$(APPLY)" != 1 -o "$(WAS_TMUX_LAUNCH)" = 1 || (echo 'Applied capacity runs must use make capacity-start or capacity-continue.' >&2; exit 2)
	@test -n "$(TEST_RECIPIENTS)" -a "$(TEST_RECIPIENTS)" != 'operator@example.gov' || (echo 'Set TEST_RECIPIENTS to approved test recipients.' >&2; exit 2)
	@set -- --workload-label "$(CAPACITY_WORKLOAD_LABEL)" \
	  --workers "$(BATCH_WORKERS)" --expected-candidates "$(CAPACITY_EXPECTED_CANDIDATES)" \
	  --days-back "$(BATCH_DAYS_BACK)" --lookback-days "$(TRACKER_LOOKBACK_DAYS)" \
	  --test-recipients "$(TEST_RECIPIENTS)"; \
	if [ -n "$(CAPACITY_RUN_ID)" ]; then set -- "$$@" --run-id "$(CAPACITY_RUN_ID)"; fi; \
	case "$(CAPACITY_ACTION)" in start) ;; \
	  continue) if [ -n "$(CAPACITY_CONTINUE_RUN_ID)" ]; then \
	    set -- "$$@" --continue-run "$(CAPACITY_CONTINUE_RUN_ID)"; \
	    else set -- "$$@" --continue-latest; fi ;; \
	  *) echo 'CAPACITY_ACTION must be start or continue.' >&2; exit 2 ;; esac; \
	case "$(APPLY)" in 0) ;; 1) mkdir -p "$(OUTPUT_DIR)"; set -- "$$@" --apply ;; \
	  *) echo 'APPLY must be 0 or 1.' >&2; exit 2 ;; esac; \
	PYTHONPATH=src "$(PYTHON)" -m was_reports.commands.capacity_test \
	  --worker-backend docker --worker-image "$(IMAGE)" \
	  --env-file "$(ENV_FILE)" --output-root "$(OUTPUT_DIR)" "$$@"

capacity-status:
	@PYTHONPATH=src "$(PYTHON)" -m was_reports.commands.tmux_batch status --workflow capacity

capacity-attach:
	@PYTHONPATH=src "$(PYTHON)" -m was_reports.commands.tmux_batch attach --workflow capacity

capacity-console:
	@PYTHONPATH=src "$(PYTHON)" -m was_reports.commands.tmux_batch console --workflow capacity

capacity-stop:
	@PYTHONPATH=src "$(PYTHON)" -m was_reports.commands.tmux_batch stop --workflow capacity

capacity-cleanup:
	@set -- cleanup --workflow capacity --working-directory "$(CURDIR)" \
	  --retention-hours "$(TMUX_CLEANUP_RETENTION_HOURS)"; \
	case "$(TMUX_CLEANUP_APPLY)" in 0) ;; 1) set -- "$$@" --apply ;; \
	  *) echo 'TMUX_CLEANUP_APPLY must be 0 or 1.' >&2; exit 2 ;; esac; \
	case "$(TMUX_CLEANUP_ACKNOWLEDGE_FAILURES)" in 0) ;; \
	  1) test -n "$(TMUX_SESSION)" || { \
	    echo 'Set TMUX_SESSION to the exact failed capacity session.' >&2; exit 2; \
	  }; set -- "$$@" --acknowledge-failures --session "$(TMUX_SESSION)" ;; \
	  *) echo 'TMUX_CLEANUP_ACKNOWLEDGE_FAILURES must be 0 or 1.' >&2; exit 2 ;; esac; \
	PYTHONPATH=src "$(PYTHON)" -m was_reports.commands.tmux_batch "$$@"

recent-scan-batch-preflight:
	docker run --rm $(DOCKER_HOST_USER) --env-file $(ENV_FILE) --entrypoint python $(IMAGE) -m was_reports.commands.batch_preflight --days-back "$(BATCH_DAYS_BACK)" $(if $(strip $(TAG)),--tag "$(TAG)")

recent-scan-batch-preflight-local:
	PYTHONPATH=src $(PYTHON) -m was_reports.commands.batch_preflight --days-back "$(BATCH_DAYS_BACK)" $(if $(strip $(TAG)),--tag "$(TAG)")

.PHONY: _recent-scan-batch-foreground recent-scan-batch-status recent-scan-batch-attach recent-scan-batch-console recent-scan-batch-stop recent-scan-batch-cleanup orphan-worker-cleanup tmux-cleanup

recent-scan-batch:
	@$(MAKE) orphan-worker-cleanup ORPHAN_CLEANUP_APPLY=1
	@PYTHONPATH=src "$(PYTHON)" -m was_reports.commands.tmux_batch start \
	  --workflow production --working-directory "$(CURDIR)"

_recent-scan-batch-foreground:
	@test "$(WAS_TMUX_LAUNCH)" = 1 || (echo 'Use make recent-scan-batch to start the persistent production session.' >&2; exit 2)
	@set -- --workers "$(BATCH_WORKERS)" --worker-backend docker \
	  --worker-image "$(IMAGE)" --env-file "$(ENV_FILE)" \
	  --output-root "$(OUTPUT_DIR)" --days-back "$(BATCH_DAYS_BACK)" \
	  --lookback-days "$(TRACKER_LOOKBACK_DAYS)" --apply; \
	if [ -n "$(BATCH_RUN_ID)" ]; then set -- "$$@" --run-id "$(BATCH_RUN_ID)"; fi; \
	if [ -n "$(BATCH_TEST_RECIPIENTS)" ]; then \
	  set -- "$$@" --test-recipients "$(BATCH_TEST_RECIPIENTS)"; \
	else \
	  set -- "$$@" --delete-apps; \
	fi; \
	PYTHONPATH=src "$(PYTHON)" -m was_reports.commands.batch_coordinator "$$@"

recent-scan-batch-status:
	@PYTHONPATH=src "$(PYTHON)" -m was_reports.commands.tmux_batch status --workflow production

recent-scan-batch-attach:
	@PYTHONPATH=src "$(PYTHON)" -m was_reports.commands.tmux_batch attach --workflow production

recent-scan-batch-console:
	@PYTHONPATH=src "$(PYTHON)" -m was_reports.commands.tmux_batch console --workflow production

recent-scan-batch-stop:
	@PYTHONPATH=src "$(PYTHON)" -m was_reports.commands.tmux_batch stop --workflow production

recent-scan-batch-cleanup:
	@set -- cleanup --workflow production --working-directory "$(CURDIR)" \
	  --retention-hours "$(TMUX_CLEANUP_RETENTION_HOURS)"; \
	case "$(TMUX_CLEANUP_APPLY)" in 0) ;; 1) set -- "$$@" --apply ;; \
	  *) echo 'TMUX_CLEANUP_APPLY must be 0 or 1.' >&2; exit 2 ;; esac; \
	case "$(TMUX_CLEANUP_ACKNOWLEDGE_FAILURES)" in 0) ;; \
	  1) test -n "$(TMUX_SESSION)" || { \
	    echo 'Set TMUX_SESSION to the exact failed production session.' >&2; exit 2; \
	  }; set -- "$$@" --acknowledge-failures --session "$(TMUX_SESSION)" ;; \
	  *) echo 'TMUX_CLEANUP_ACKNOWLEDGE_FAILURES must be 0 or 1.' >&2; exit 2 ;; esac; \
	PYTHONPATH=src "$(PYTHON)" -m was_reports.commands.tmux_batch "$$@"

orphan-worker-cleanup:
	@set -- --minimum-age-hours "$(ORPHAN_CLEANUP_MINIMUM_AGE_HOURS)"; \
	case "$(ORPHAN_CLEANUP_APPLY)" in 0) ;; 1) set -- "$$@" --apply ;; \
	  *) echo 'ORPHAN_CLEANUP_APPLY must be 0 or 1.' >&2; exit 2 ;; esac; \
	PYTHONPATH=src "$(PYTHON)" -m was_reports.commands.orphan_worker_cleanup "$$@"

tmux-cleanup:
	@production_status=0; capacity_status=0; \
	$(MAKE) recent-scan-batch-cleanup || production_status=$$?; \
	$(MAKE) capacity-cleanup || capacity_status=$$?; \
	if [ "$$production_status" -ne 0 ] || [ "$$capacity_status" -ne 0 ]; then \
	  echo 'One or more tmux cleanup workflows failed.' >&2; exit 1; \
	fi

recent-scan-batch-assignee-test:
	@test -n "$(TEST_RECIPIENTS)" -a "$(TEST_RECIPIENTS)" != 'operator@example.gov' || (echo 'Set TEST_RECIPIENTS to an email-enabled WAS functional-test recipient.' >&2; exit 2)
	@echo 'All batch reports and digests will be sent only to $(TEST_RECIPIENTS).'
	@echo 'Qualys web application deletion is disabled for this recipient-override test.'
	@echo 'BATCH_DAYS_BACK must be all or an integer of at least 1; 1 means today only.'
	@echo 'Selected report lookback: $(BATCH_DAYS_BACK) calendar days (all removes the date limit).'
	$(MAKE) recent-scan-batch BATCH_WORKERS="$(BATCH_WORKERS)" BATCH_TEST_RECIPIENTS="$(TEST_RECIPIENTS)" BATCH_DAYS_BACK="$(BATCH_DAYS_BACK)"

recent-scan-batch-test:
	mkdir -p $(OUTPUT_DIR)
	docker run --rm $(DOCKER_HOST_USER) --env-file $(ENV_FILE) -v $(OUTPUT_DIR):/output $(IMAGE) --recent-scans --create-missing-password --continue-on-error --send-email --send-assignee-digests --test-recipients "$(TEST_RECIPIENTS)" --dry-run-email --limit 1

logs-latest:
	PYTHONPATH=src "$(PYTHON)" -m was_reports.commands.log_diagnostics \
	  --root "$(OUTPUT_DIR)/logs/batches" --latest --mode summary --limit "$(LOG_LIMIT)"

logs-summary:
	@test -n "$(LOG_BATCH_ID)" || (echo 'LOG_BATCH_ID is required.' >&2; exit 2)
	PYTHONPATH=src "$(PYTHON)" -m was_reports.commands.log_diagnostics \
	  --root "$(OUTPUT_DIR)/logs/batches" --batch-id "$(LOG_BATCH_ID)" \
	  --mode summary --limit "$(LOG_LIMIT)"

logs-errors:
	@test -n "$(LOG_BATCH_ID)" || (echo 'LOG_BATCH_ID is required.' >&2; exit 2)
	PYTHONPATH=src "$(PYTHON)" -m was_reports.commands.log_diagnostics \
	  --root "$(OUTPUT_DIR)/logs/batches" --batch-id "$(LOG_BATCH_ID)" \
	  --mode errors --limit "$(LOG_LIMIT)"

logs-tag:
	@test -n "$(LOG_BATCH_ID)" || (echo 'LOG_BATCH_ID is required.' >&2; exit 2)
	@test -n "$(LOG_TAG)" || (echo 'LOG_TAG is required.' >&2; exit 2)
	PYTHONPATH=src "$(PYTHON)" -m was_reports.commands.log_diagnostics \
	  --root "$(OUTPUT_DIR)/logs/batches" --batch-id "$(LOG_BATCH_ID)" \
	  --mode tag --tag "$(LOG_TAG)" --limit "$(LOG_LIMIT)"

single-report:
	@test -n "$(TAG)" || (echo 'TAG is required. Use: make single-report TAG="CUSTOMER_TAG"' >&2; exit 1)
	mkdir -p $(OUTPUT_DIR)
	docker run --rm $(DOCKER_HOST_USER) --env-file $(ENV_FILE) -v $(OUTPUT_DIR):/output $(IMAGE) --recent-scans --tag "$(TAG)" --create-missing-password --send-email

manual-report:
	@test -n "$(TAG)" || (echo 'TAG is required. Use: make manual-report TAG="CUSTOMER_TAG"' >&2; exit 1)
	mkdir -p $(OUTPUT_DIR)
	docker run --rm $(DOCKER_HOST_USER) --env-file $(ENV_FILE) -v $(OUTPUT_DIR):/output $(IMAGE) --recent-scans --skip-tracker-refresh --tag "$(TAG)" --include-manual --create-missing-password --continue-on-error --send-email --limit 1

recover-manual-reports:
	@test -n "$(MANUAL_TRACKER_IDS)" || (echo 'MANUAL_TRACKER_IDS is required.' >&2; exit 2)
	@test "$(RECOVERY_CAUSE)" = 'password-validation' -o "$(RECOVERY_CAUSE)" = 'qualys-read-timeout' -o "$(RECOVERY_CAUSE)" = 'http-400' || (echo 'RECOVERY_CAUSE must be password-validation, qualys-read-timeout, or http-400.' >&2; exit 2)
	@set -- --tracker-ids "$(MANUAL_TRACKER_IDS)" --cause "$(RECOVERY_CAUSE)" --days-back "$(DAYS_BACK)"; \
	if [ -n "$(TEST_RECIPIENTS)" ] && [ "$(TEST_RECIPIENTS)" != 'operator@example.gov' ]; then \
	  set -- "$$@" --test-recipients "$(TEST_RECIPIENTS)"; \
	fi; \
	if [ -n "$(REPLAY_ID)" ]; then set -- "$$@" --replay-id "$(REPLAY_ID)"; fi; \
	case "$(APPLY)" in \
	  0) ;; \
	  1) test "$(RECOVERY_CONFIRM)" = 'RECOVER' || { echo 'APPLY=1 requires RECOVERY_CONFIRM=RECOVER.' >&2; exit 2; }; \
	     mkdir -p "$(OUTPUT_DIR)"; set -- "$$@" --apply --confirm RECOVER --send-email ;; \
	  *) echo 'APPLY must be 0 or 1.' >&2; exit 2 ;; \
	esac; \
	docker run --rm $(DOCKER_HOST_USER) --env-file "$(ENV_FILE)" -v "$(OUTPUT_DIR):/output" \
	  --entrypoint python $(IMAGE) -m was_reports.commands.recover_manual_reports "$$@"

recover-interrupted-batch:
	@test -n "$(BATCH_ID)" || (echo 'BATCH_ID is required.' >&2; exit 2)
	@set -- --batch-id "$(BATCH_ID)" --output-root /output; \
	if [ -n "$(TEST_RECIPIENTS)" ]; then \
	  set -- "$$@" --test-recipients "$(TEST_RECIPIENTS)"; \
	fi; \
	if [ -n "$(MISSING_REPORT_RUN_IDS)" ]; then \
	  set -- "$$@" --replace-missing-report-runs "$(MISSING_REPORT_RUN_IDS)"; \
	fi; \
	case "$(APPLY)" in \
	  0) ;; \
	  1) test "$(RECOVERY_CONFIRM)" = 'RECOVER_INTERRUPTED_BATCH' || { echo 'APPLY=1 requires RECOVERY_CONFIRM=RECOVER_INTERRUPTED_BATCH.' >&2; exit 2; }; \
	     test "$(RECOVERY_SEND_EMAIL)" = '1' || { echo 'APPLY=1 requires RECOVERY_SEND_EMAIL=1.' >&2; exit 2; }; \
	     test "$(RECOVERY_SEND_FINAL_SUMMARY)" = '1' || { echo 'APPLY=1 requires RECOVERY_SEND_FINAL_SUMMARY=1.' >&2; exit 2; }; \
	     set -- "$$@" --apply --confirm RECOVER_INTERRUPTED_BATCH --send-email --send-final-summary; \
	     if [ -n "$(MISSING_REPORT_RUN_IDS)" ]; then \
	       test "$(REPLACEMENT_CONFIRM)" = 'REPLACE_MISSING_QUALYS_REPORTS' || { echo 'Missing-report replacement requires REPLACEMENT_CONFIRM=REPLACE_MISSING_QUALYS_REPORTS.' >&2; exit 2; }; \
	       set -- "$$@" --replacement-confirm REPLACE_MISSING_QUALYS_REPORTS; \
	     fi ;; \
	  *) echo 'APPLY must be 0 or 1.' >&2; exit 2 ;; \
	esac; \
	docker run --rm $(DOCKER_HOST_USER) --env-file "$(ENV_FILE)" \
	  -v "$(OUTPUT_DIR):/output" --entrypoint python $(IMAGE) \
	  -m was_reports.commands.recover_interrupted_batch "$$@"

reconcile-email-delivery:
	@test -n "$${REPORT_RUN_ID}" || (echo 'REPORT_RUN_ID is required.' >&2; exit 2)
	@test "$${RECONCILIATION_ACTION}" = 'inspect' -o "$${RECONCILIATION_ACTION}" = 'confirm-delivered' -o "$${RECONCILIATION_ACTION}" = 'retry-confirmed-undelivered' || (echo 'RECONCILIATION_ACTION must be inspect, confirm-delivered, or retry-confirmed-undelivered.' >&2; exit 2)
	@set -- "$${RECONCILIATION_ACTION}" --report-run-id "$${REPORT_RUN_ID}"; \
	if [ "$${RECONCILIATION_ACTION}" != 'inspect' ]; then \
	  test -n "$${RECONCILIATION_REFERENCE}" || { echo 'RECONCILIATION_REFERENCE is required.' >&2; exit 2; }; \
	  set -- "$$@" --evidence-reference "$${RECONCILIATION_REFERENCE}"; \
	fi; \
	if [ "$${RECONCILIATION_ACTION}" = 'retry-confirmed-undelivered' ]; then \
	  case "$${USE_STORED_CUSTOMER_RECIPIENTS}" in \
	    0) test -n "$${TEST_RECIPIENTS}" -a "$${TEST_RECIPIENTS}" != 'operator@example.gov' || { echo 'Set TEST_RECIPIENTS to approved functional-test recipients, or explicitly set USE_STORED_CUSTOMER_RECIPIENTS=1.' >&2; exit 2; }; \
	       set -- "$$@" --test-recipients "$${TEST_RECIPIENTS}" ;; \
	    1) set -- "$$@" --use-stored-customer-recipients ;; \
	    *) echo 'USE_STORED_CUSTOMER_RECIPIENTS must be 0 or 1.' >&2; exit 2 ;; \
	  esac; \
	fi; \
	case "$${APPLY}" in \
	  0) ;; \
	  1) test -n "$${RECONCILIATION_CONFIRM}" || { echo 'APPLY=1 requires RECONCILIATION_CONFIRM.' >&2; exit 2; }; \
	     set -- "$$@" --apply --confirm "$${RECONCILIATION_CONFIRM}" ;; \
	  *) echo 'APPLY must be 0 or 1.' >&2; exit 2 ;; \
	esac; \
	docker run --rm $(DOCKER_HOST_USER) --env-file "$(ENV_FILE)" \
	  --entrypoint was-reconcile-delivery "$(IMAGE)" "$$@"

.PHONY: reconcile-qualys-report
reconcile-qualys-report: export ARTIFACT := $(ARTIFACT)
reconcile-qualys-report: export REPLACEMENT_CONFIRM := $(REPLACEMENT_CONFIRM)
reconcile-qualys-report: export FORCE_REPLACE := $(FORCE_REPLACE)
reconcile-qualys-report:
	@test -n "$${REPORT_RUN_ID}" || { echo 'REPORT_RUN_ID is required.' >&2; exit 2; }
	@case "$${ARTIFACT}" in detail|xml) ;; *) echo 'ARTIFACT must be detail or xml.' >&2; exit 2 ;; esac
	mkdir -p $(OUTPUT_DIR)
	@set -- --report-run-id "$${REPORT_RUN_ID}" --artifact "$${ARTIFACT}"; \
	case "$${APPLY}" in \
	  0) ;; 1) set -- "$$@" --apply ;; \
	  *) echo 'APPLY must be 0 or 1.' >&2; exit 2 ;; \
	esac; \
	case "$${REPLACEMENT_CONFIRM}" in \
	  '') ;; \
	  REPLACE) test "$${APPLY}" = 1 || { echo 'Replacement requires APPLY=1.' >&2; exit 2; }; \
	    set -- "$$@" --replace ;; \
	  *) echo 'REPLACEMENT_CONFIRM must be empty or REPLACE.' >&2; exit 2 ;; \
	esac; \
	case "$${FORCE_REPLACE}" in \
	  '') ;; \
	  1) test "$${REPLACEMENT_CONFIRM}" = 'REPLACE' || { echo 'FORCE_REPLACE=1 requires REPLACEMENT_CONFIRM=REPLACE.' >&2; exit 2; }; \
	     set -- "$$@" --force-replace ;; \
	  *) echo 'FORCE_REPLACE must be empty or 1.' >&2; exit 2 ;; \
	esac; \
	docker run --rm $(DOCKER_HOST_USER) --env-file "$${ENV_FILE}" \
	  -v "$(OUTPUT_DIR):/output" \
	  --entrypoint python "$${IMAGE}" -m was_reports.commands.reconcile_qualys_report "$$@"

.PHONY: resume-reconciled-reports
resume-reconciled-reports: export RESUME_CONFIRM := $(RESUME_CONFIRM)
resume-reconciled-reports:
	@test -n "$${REPORT_RUN_IDS}" || { echo 'REPORT_RUN_IDS is required.' >&2; exit 2; }
	mkdir -p $(OUTPUT_DIR)
	@set -- --run-ids "$${REPORT_RUN_IDS}"; \
	case "$${APPLY}" in \
	  0) ;; \
	  1) test "$${RESUME_CONFIRM}" = RESUME || { echo 'APPLY=1 requires RESUME_CONFIRM=RESUME.' >&2; exit 2; }; \
	     set -- "$$@" --apply --confirm RESUME --send-email ;; \
	  *) echo 'APPLY must be 0 or 1.' >&2; exit 2 ;; \
	esac; \
	docker run --rm $(DOCKER_HOST_USER) --env-file "$${ENV_FILE}" \
	  -v "$(OUTPUT_DIR):/output" \
	  --entrypoint python "$${IMAGE}" -m was_reports.commands.resume_reconciled_reports "$$@"

.PHONY: on-demand-report

on-demand-report:
	@test -n "$(TAG)" || (echo 'TAG is required.' >&2; exit 1)
	mkdir -p $(OUTPUT_DIR)
	@set -- --tag "$(TAG)" --create-missing-password; \
	if [ -n "$(TRACKER_ID)" ]; then set -- "$$@" --tracker-id "$(TRACKER_ID)"; fi; \
	case "$(SEND_EMAIL)" in \
	  0) ;; \
	  1) test -n "$(TEST_RECIPIENTS)" && test "$(TEST_RECIPIENTS)" != 'operator@example.gov' || { echo 'Set TEST_RECIPIENTS to an approved address.' >&2; exit 1; }; \
	     set -- "$$@" --send-email --test-recipients "$(TEST_RECIPIENTS)" ;; \
	  *) echo 'SEND_EMAIL must be 0 or 1.' >&2; exit 1 ;; \
	esac; \
	docker run --rm $(DOCKER_HOST_USER) --env-file $(ENV_FILE) -v $(OUTPUT_DIR):/output --entrypoint was-report-on-demand $(IMAGE) "$$@"

.PHONY: test-report-replay test-targets-removed

test-targets-removed:
	@test -n "$(TARGETS_REMOVED_TRACKER_IDS)" || (echo 'Set TARGETS_REMOVED_TRACKER_IDS to reviewed tracker IDs.' >&2; exit 2)
	$(MAKE) test-report-replay \
	  TARGETS_REMOVED_TRACKER_IDS="$(TARGETS_REMOVED_TRACKER_IDS)" \
	  TEST_RECIPIENTS="$(TEST_RECIPIENTS)" DAYS_BACK="$(DAYS_BACK)" \
	  REPLAY_ID="$(REPLAY_ID)" APPLY="$(APPLY)"

test-report-replay:
	@test -n "$(TEST_RECIPIENTS)" -a "$(TEST_RECIPIENTS)" != 'operator@example.gov' || (echo 'Set TEST_RECIPIENTS to an email-enabled assignee.' >&2; exit 2)
	@set -- --days-back "$(DAYS_BACK)" --test-recipients "$(TEST_RECIPIENTS)"; \
	if [ -n "$(REPORT_RUN_IDS)" ]; then set -- "$$@" --report-run-ids "$(REPORT_RUN_IDS)"; fi; \
	if [ -n "$(MANUAL_TRACKER_IDS)" ]; then set -- "$$@" --manual-tracker-ids "$(MANUAL_TRACKER_IDS)"; fi; \
	if [ -n "$(TARGETS_REMOVED_TRACKER_IDS)" ]; then set -- "$$@" --targets-removed-tracker-ids "$(TARGETS_REMOVED_TRACKER_IDS)"; fi; \
	if [ -n "$(REPLAY_ID)" ]; then set -- "$$@" --replay-id "$(REPLAY_ID)"; fi; \
	case "$(APPLY)" in \
	  0) ;; \
	  1) test -n "$(REPLAY_ID)" || { echo 'APPLY=1 requires REPLAY_ID, a stable UUID.' >&2; exit 2; }; \
	     mkdir -p "$(OUTPUT_DIR)"; set -- "$$@" --apply ;; \
	  *) echo 'APPLY must be 0 or 1.' >&2; exit 2 ;; \
	esac; \
	docker run --rm $(DOCKER_HOST_USER) --env-file $(ENV_FILE) -v $(OUTPUT_DIR):/output \
	  --entrypoint python $(IMAGE) -m was_reports.commands.test_replay "$$@"

special-cases:
	docker run --rm --env-file $(ENV_FILE) $(IMAGE) was-special-cases list

stakeholder-export:
	mkdir -p $(OUTPUT_DIR)
	docker run --rm $(DOCKER_HOST_USER) --env-file $(ENV_FILE) -v $(OUTPUT_DIR):/output $(IMAGE) was-stakeholders export-csv --output /output/was-stakeholders.csv

stakeholder-import:
	@test -n "$(INPUT_CSV)" || (echo 'INPUT_CSV is required. Use: make stakeholder-import INPUT_CSV="/path/to/file.csv"' >&2; exit 1)
	@test -f "$(INPUT_CSV)" || (echo 'INPUT_CSV does not exist or is not a file.' >&2; exit 1)
	mkdir -p $(OUTPUT_DIR)
	@input_directory="$$(cd "$$(dirname "$(INPUT_CSV)")" && pwd)"; \
	input_name="$$(basename "$(INPUT_CSV)")"; \
	docker run --rm $(DOCKER_HOST_USER) --env-file $(ENV_FILE) \
		-v "$$input_directory:/input:ro" \
		-v "$(OUTPUT_DIR):/output" \
		$(IMAGE) was-stakeholders import-csv \
		--input "/input/$$input_name" \
		--prepared-output "/output/$$(basename "$(STAKEHOLDER_IMPORT_OUTPUT)")" \
		--confirm

tracker-csv:
	mkdir -p $(OUTPUT_DIR)
	@if [ -n "$(ASSIGNEE)" ]; then \
		docker run --rm $(DOCKER_HOST_USER) --env-file $(ENV_FILE) -v $(OUTPUT_DIR):/output $(IMAGE) was-tracker export-csv --assignee "$(ASSIGNEE)" --days-back "$(DAYS_BACK)" --output /output/was-daily-tracker.csv; \
	else \
		docker run --rm $(DOCKER_HOST_USER) --env-file $(ENV_FILE) -v $(OUTPUT_DIR):/output $(IMAGE) was-tracker export-csv --output /output/was-daily-tracker.csv; \
	fi

tracker-import:
	@test -n "$(INPUT_XLSX)" || (echo 'INPUT_XLSX is required. Use: make tracker-import INPUT_XLSX="/path/to/file.xlsx"' >&2; exit 1)
	@test -f "$(INPUT_XLSX)" || (echo 'INPUT_XLSX does not exist or is not a file.' >&2; exit 1)
	@input_directory="$$(cd "$$(dirname "$(INPUT_XLSX)")" && pwd)"; \
	input_name="$$(basename "$(INPUT_XLSX)")"; \
	docker run --rm $(DOCKER_HOST_USER) --env-file $(ENV_FILE) \
		-v "$$input_directory:/input:ro" \
		$(IMAGE) was-tracker import-xlsx --input "/input/$$input_name" --confirm

tracker-table:
	mkdir -p $(OUTPUT_DIR)
	@set -- was-tracker show --days-back "$(DAYS_BACK)"; \
	if [ -n "$(ASSIGNEE)" ]; then set -- "$$@" --assignee "$(ASSIGNEE)"; fi; \
	if [ -n "$(REPORT_STATUS)" ]; then set -- "$$@" --report-status "$(REPORT_STATUS)"; fi; \
	docker run --rm $(DOCKER_HOST_USER) --env-file $(ENV_FILE) -v $(OUTPUT_DIR):/output $(IMAGE) "$$@"

report-errors:
	mkdir -p $(OUTPUT_DIR)
	@set -- was-tracker errors --days-back "$(DAYS_BACK)"; \
	if [ -n "$(TAG)" ]; then set -- "$$@" --tag "$(TAG)"; fi; \
	docker run --rm $(DOCKER_HOST_USER) --env-file $(ENV_FILE) -v $(OUTPUT_DIR):/output $(IMAGE) "$$@"

tracker-mark-sent:
	@test -n "$(TRACKER_ID)" || (echo 'TRACKER_ID is required.' >&2; exit 1)
	@test -n "$(SENT_DATE)" || (echo 'SENT_DATE is required in YYYY-MM-DD format.' >&2; exit 1)
	docker run --rm --env-file $(ENV_FILE) $(IMAGE) was-tracker mark-sent --tracker-id "$(TRACKER_ID)" --sent-date "$(SENT_DATE)" --confirm

update-tracker:
	mkdir -p $(OUTPUT_DIR)
	docker run --rm $(DOCKER_HOST_USER) --env-file $(ENV_FILE) -v $(OUTPUT_DIR):/output $(IMAGE) was-update-tracker

update-tracker-delete-apps:
	mkdir -p $(OUTPUT_DIR)
	docker run --rm $(DOCKER_HOST_USER) --env-file $(ENV_FILE) -v $(OUTPUT_DIR):/output $(IMAGE) was-update-tracker --delete-apps

assignee-digests:
	@test -n "$(BATCH_ID)" || (echo 'BATCH_ID is required for a combined batch summary.' >&2; exit 1)
	mkdir -p $(OUTPUT_DIR)
	docker run --rm $(DOCKER_HOST_USER) --env-file $(ENV_FILE) -v $(OUTPUT_DIR):/output --entrypoint python $(IMAGE) -m was_reports.reporting.analyst_summaries --phase final --batch-id "$(BATCH_ID)" --dry-run
