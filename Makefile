.PHONY: build install clean test poll

# Paths
SWIFT_SRC = Sources/FindMyCapture/main.swift
BIN_DIR = bin
BINARY = $(BIN_DIR)/findmy-capture
VENV = .venv

# Swift compilation flags
SWIFT_FLAGS = -O -import-objc-header /dev/null

# ============================================================
# Build
# ============================================================

build: $(BINARY)
	@echo "✓ Swift binary built: $(BINARY)"

$(BINARY): $(SWIFT_SRC)
	@mkdir -p $(BIN_DIR)
	swiftc $(SWIFT_SRC) -o $(BINARY) \
		-framework Vision \
		-framework AppKit \
		-framework CoreGraphics \
		-framework Foundation
	@chmod +x $(BINARY)

# ============================================================
# Python environment
# ============================================================

venv: $(VENV)/bin/activate

$(VENV)/bin/activate:
	python3 -m venv $(VENV)
	$(VENV)/bin/pip install --upgrade pip
	$(VENV)/bin/pip install -e .
	@echo "✓ Virtual environment created. Run: source $(VENV)/bin/activate"

install: build venv
	@echo ""
	@echo "============================================"
	@echo " AirTag Tracker installed!"
	@echo "============================================"
	@echo ""
	@echo " 1. Activate the virtual environment:"
	@echo "    source $(VENV)/bin/activate"
	@echo ""
	@echo " 2. Run a poll (Find My must be open):"
	@echo "    airtag poll"
	@echo ""
	@echo " 3. Or run full pipeline:"
	@echo "    airtag poll --full"
	@echo ""
	@echo " 4. View history:"
	@echo "    airtag list"
	@echo "    airtag history --all"
	@echo ""
	@echo " 5. Start background service:"
	@echo "    airtag service install"
	@echo ""

# ============================================================
# Development
# ============================================================

poll: build
	@$(BINARY) capture

poll-full: build
	@$(BINARY) full

screenshot: build
	@$(BINARY) screenshot /tmp/findmy_debug.png
	@echo "Screenshot saved to /tmp/findmy_debug.png"

# Quick test: capture + show raw OCR
test-ocr: build
	@echo "=== Raw OCR output ==="
	@$(BINARY) capture | python3 -m json.tool

# ============================================================
# Clean
# ============================================================

clean:
	rm -rf $(BIN_DIR) $(VENV) build dist *.egg-info
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	@echo "✓ Cleaned"

# ============================================================
# Service management
# ============================================================

service-install: install
	$(VENV)/bin/airtag service install

service-uninstall:
	$(VENV)/bin/airtag service uninstall

service-status:
	$(VENV)/bin/airtag service status
