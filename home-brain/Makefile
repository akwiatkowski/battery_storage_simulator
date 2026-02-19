PYTHON ?= python

# HA deployment config — set in environment or .env
HA_HOST ?= homeassistant.local
HA_USER ?= root
HA_ADDON_DIR ?= /addons/local/home_brain

.PHONY: test lint typecheck clean build-web watch-web estimate-thermal deploy

test:
	$(PYTHON) -m pytest tests/ -v

lint:
	$(PYTHON) -m ruff check home_brain/ tests/

typecheck:
	$(PYTHON) -m mypy home_brain/ --ignore-missing-imports

build-web:
	npx esbuild home_brain/static/src/home-app.jsx --bundle --outfile=home_brain/static/dist/home.js --format=esm --jsx-factory=h --jsx-fragment=Fragment --loader:.jsx=jsx --minify --charset=utf8
	npx esbuild home_brain/static/src/app.jsx --bundle --outfile=home_brain/static/dist/app.js --format=esm --jsx-factory=h --jsx-fragment=Fragment --loader:.jsx=jsx --minify --charset=utf8
	npx esbuild home_brain/static/src/thermal-app.jsx --bundle --outfile=home_brain/static/dist/thermal.js --format=esm --jsx-factory=h --jsx-fragment=Fragment --loader:.jsx=jsx --minify --charset=utf8
	npx esbuild home_brain/static/src/config-app.jsx --bundle --outfile=home_brain/static/dist/config.js --format=esm --jsx-factory=h --jsx-fragment=Fragment --loader:.jsx=jsx --minify --charset=utf8

watch-web:
	node esbuild.config.mjs --watch

estimate-thermal:
	$(PYTHON) scripts/estimate_thermal.py

estimate-thermal-dry:
	$(PYTHON) scripts/estimate_thermal.py --dry-run

deploy: build-web
	@echo "Packing deployment archive..."
	tar czf /tmp/home_brain_deploy.tar.gz \
		--exclude='.data' --exclude='__pycache__' --exclude='.pytest_cache' \
		--exclude='node_modules' --exclude='.env' --exclude='scripts' \
		--exclude='tests' --exclude='home_brain/static/src' \
		--exclude='.git' --exclude='package.json' --exclude='package-lock.json' \
		--exclude='esbuild.config.mjs' --exclude='config.local.json' \
		config.yaml run.py requirements.txt Dockerfile home_brain/ rootfs/
	ssh $(HA_USER)@$(HA_HOST) 'mkdir -p $(HA_ADDON_DIR)'
	scp /tmp/home_brain_deploy.tar.gz $(HA_USER)@$(HA_HOST):/tmp/
	ssh $(HA_USER)@$(HA_HOST) 'cd $(HA_ADDON_DIR) && rm -rf home_brain/ rootfs/ && tar xzf /tmp/home_brain_deploy.tar.gz && rm /tmp/home_brain_deploy.tar.gz'
	rm /tmp/home_brain_deploy.tar.gz
	@echo "Deployed. Restart addon from HA UI or run:"
	@echo "  ssh $(HA_USER)@$(HA_HOST) 'ha addons restart local_home_brain'"

clean:
	find . -type d -name __pycache__ -exec rm -rf {} +
	find . -type f -name "*.pyc" -delete
	rm -rf home_brain/static/dist/
