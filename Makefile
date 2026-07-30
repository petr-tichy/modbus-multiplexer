MODBUS_MULTIPLEXER_IMAGE_NAME  ?= embedded-focus/modbus-multiplexer
MODBUS_MULTIPLEXER_IMAGE_TAG   ?= latest

PLATFORMS ?= linux/amd64,linux/arm64

build-multiplatform: ## Build multi-platform image (linux/amd64 and linux/arm64)
	docker buildx build --platform $(PLATFORMS) -f Dockerfile -t $(MODBUS_MULTIPLEXER_IMAGE_NAME):$(MODBUS_MULTIPLEXER_IMAGE_TAG) .

help: ## Show this help
	@grep -hE '^[a-zA-Z0-9_-]+:.*##' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*##"}; {printf "  %-30s %s\n", $$1, $$2}'

test: ## Run tests of this project
	uv run pytest

.PHONY: help build-multiplatform
