# Changelog

## [0.5.0](https://github.com/ernestomancebo/coolhunter/compare/v0.4.1...v0.5.0) (2026-12-25)


### Features

* **web:** chat empty state with progress, cards and starter prompts ([#111](https://github.com/ernestomancebo/coolhunter/issues/111)) ([513714e](https://github.com/ernestomancebo/coolhunter/commit/513714e388a892aa008783a1f1f5154649351c2e))
* **web:** collapsible sidebar with the user menu at the bottom ([#110](https://github.com/ernestomancebo/coolhunter/issues/110)) ([d9effa6](https://github.com/ernestomancebo/coolhunter/commit/d9effa6c3a577515c07ed3d8f322ba1109ab4b82))
* **web:** profile strip reads "Your profile · N of 6" with a next step ([#126](https://github.com/ernestomancebo/coolhunter/issues/126)) ([7687b88](https://github.com/ernestomancebo/coolhunter/commit/7687b88501c2aecf9eebc19818614a4c234b7348))
* **web:** quieter chat header, renamable title and one result-card pattern ([#125](https://github.com/ernestomancebo/coolhunter/issues/125)) ([21eba20](https://github.com/ernestomancebo/coolhunter/commit/21eba20dab376cf4025a4adf418b4a41c136396c))

## [0.4.1](https://github.com/ernestomancebo/coolhunter/compare/v0.4.0...v0.4.1) (2026-12-25)


### Features

* bridge structlog events to Logfire behind an allowlist ([#95](https://github.com/ernestomancebo/coolhunter/issues/95)) ([012c382](https://github.com/ernestomancebo/coolhunter/commit/012c3824b8b8a6a7c0011683f302dcb29b169c07))
* **web:** confirm steps, one Tile, profile rows and landing on the design tokens ([#97](https://github.com/ernestomancebo/coolhunter/issues/97)) ([f37fda2](https://github.com/ernestomancebo/coolhunter/commit/f37fda21624c865fc1a47af7712047b597c381d3))
* **web:** design tokens, unified result cards, confirm dialog and missing-quiz signal ([#96](https://github.com/ernestomancebo/coolhunter/issues/96)) ([dc4fc03](https://github.com/ernestomancebo/coolhunter/commit/dc4fc03a0575d7dba0a8e31ffdb8d5bcb2a84f50))


### Chores

* release 0.4.1 as a patch ([#109](https://github.com/ernestomancebo/coolhunter/issues/109)) ([ec717fa](https://github.com/ernestomancebo/coolhunter/commit/ec717fa46d735e89e1a73e3cba72eae9e30fba35))


### Continuous Integration

* deploy previews on request and push images from master only ([#99](https://github.com/ernestomancebo/coolhunter/issues/99)) ([cb37bf3](https://github.com/ernestomancebo/coolhunter/commit/cb37bf32662fd4468cd21b7f8a10ca9a285f1c47))

## [0.4.0](https://github.com/ernestomancebo/coolhunter/compare/v0.3.0...v0.4.0) (2026-12-23)


### Features

* add a 10ML MCP provider port for fragrance discovery ([#87](https://github.com/ernestomancebo/coolhunter/issues/87)) ([053483e](https://github.com/ernestomancebo/coolhunter/commit/053483eb5328e2bcf31d4bfedee0d490ffa17eae))
* fragrance tools in the conversation (stated scents, ranking, advisor) ([#91](https://github.com/ernestomancebo/coolhunter/issues/91)) ([71fea3f](https://github.com/ernestomancebo/coolhunter/commit/71fea3f646b72e7001e262e95d1ca42ed49cbfaa))
* persist confirmed clothing preferences and merge profile edits ([#75](https://github.com/ernestomancebo/coolhunter/issues/75)) ([a368f1c](https://github.com/ernestomancebo/coolhunter/commit/a368f1c64f33b84b67b6fac114a00db2602ce050))

## [0.3.0](https://github.com/ernestomancebo/coolhunter/compare/v0.2.1...v0.3.0) (2026-12-20)


### Features

* first-run onboarding and My Profile ([#62](https://github.com/ernestomancebo/coolhunter/issues/62)) ([cb717c6](https://github.com/ernestomancebo/coolhunter/commit/cb717c68ad279d43701b4d06795dfcdbaf401778))
* fragrance quiz ([#66](https://github.com/ernestomancebo/coolhunter/issues/66)) ([9b42d6f](https://github.com/ernestomancebo/coolhunter/commit/9b42d6f0064ac44298db4e27b1c0eb7be8a6f929))
* model-led shopper agent with a Postgres checkpointer behind a flag ([#41](https://github.com/ernestomancebo/coolhunter/issues/41)) ([b150bd5](https://github.com/ernestomancebo/coolhunter/commit/b150bd54605926565df7a4b8168fc8e2ceb36971))
* personal style quiz ([#65](https://github.com/ernestomancebo/coolhunter/issues/65)) ([90ca54d](https://github.com/ernestomancebo/coolhunter/commit/90ca54d324f7360c79a15348917626d3719e5daf))
* search the Shopify Global Catalog in the shopper ([#34](https://github.com/ernestomancebo/coolhunter/issues/34)) ([e4baa86](https://github.com/ernestomancebo/coolhunter/commit/e4baa86ca419d15b6967b2117e32ef602fa8f82a))


### Bug Fixes

* auto-advance the fragrance quiz and use the seal-question icon for curious ([#68](https://github.com/ernestomancebo/coolhunter/issues/68)) ([52b392d](https://github.com/ernestomancebo/coolhunter/commit/52b392d5a1e309bd86e4c373852ea50370ebeca6))
* use the intended icons on the style quiz ([#67](https://github.com/ernestomancebo/coolhunter/issues/67)) ([a99fac6](https://github.com/ernestomancebo/coolhunter/commit/a99fac65971e9546c27905082f71c61f9dbf1947))


### Performance Improvements

* slim the shopper image (1.02 GB to 759 MB) ([#72](https://github.com/ernestomancebo/coolhunter/issues/72)) ([5de2993](https://github.com/ernestomancebo/coolhunter/commit/5de2993129054dc810d28f0d2168c7d8a371e307))


### Chores

* **deps-dev:** bump @types/node from 24.19.4 to 26.6.12 in /apps/web ([#58](https://github.com/ernestomancebo/coolhunter/issues/58)) ([6224301](https://github.com/ernestomancebo/coolhunter/commit/62243011938fdd46f536f1986918fde9be9ea4c1))
* **deps-dev:** bump types-pycocotools from 2.0.0.20261122 to 2.0.0.20261206 ([#56](https://github.com/ernestomancebo/coolhunter/issues/56)) ([bf1424a](https://github.com/ernestomancebo/coolhunter/commit/bf1424a3045d4a60b3cbe491fb9877ef19ef7154))
* **deps:** bump actions/cache from 4 to 6 ([#53](https://github.com/ernestomancebo/coolhunter/issues/53)) ([91adf25](https://github.com/ernestomancebo/coolhunter/commit/91adf25cac29abb9123c2ab47fa86d775b250e44))
* **deps:** bump actions/checkout from 4 to 7 ([#50](https://github.com/ernestomancebo/coolhunter/issues/50)) ([b682998](https://github.com/ernestomancebo/coolhunter/commit/b6829987f8f9206f4471beecab36cf5f1917fe3e))
* **deps:** bump astral-sh/setup-uv from 6 to 7 ([#52](https://github.com/ernestomancebo/coolhunter/issues/52)) ([436ae63](https://github.com/ernestomancebo/coolhunter/commit/436ae631c49c09bbf61daa5d4c23e102e7b869a3))
* **deps:** bump docker/build-push-action from 6 to 7 ([#54](https://github.com/ernestomancebo/coolhunter/issues/54)) ([112f271](https://github.com/ernestomancebo/coolhunter/commit/112f2718cc4fd8d1a6c6d06581a7596d1a367c44))
* **deps:** bump dorny/paths-filter from 3 to 4 ([#49](https://github.com/ernestomancebo/coolhunter/issues/49)) ([cdad16c](https://github.com/ernestomancebo/coolhunter/commit/cdad16c3bef8cfda3c9606dae9aef56e1a6a3705))
* **deps:** bump ghcr.io/devcontainers/features/node from 1.7.1 to 2.1.2 ([#46](https://github.com/ernestomancebo/coolhunter/issues/46)) ([fdbb226](https://github.com/ernestomancebo/coolhunter/commit/fdbb2269c0b04b8adef17babe440437026fb48fd))
* **deps:** bump https://github.com/astral-sh/ruff-pre-commit from v0.17.6 to 0.17.7 ([#48](https://github.com/ernestomancebo/coolhunter/issues/48)) ([539aff4](https://github.com/ernestomancebo/coolhunter/commit/539aff4dedf2a2d28f34317f866b20320ff2a119))
* **deps:** bump https://github.com/gitleaks/gitleaks from v8.30.0 to 8.30.1 ([#47](https://github.com/ernestomancebo/coolhunter/issues/47)) ([a235461](https://github.com/ernestomancebo/coolhunter/commit/a23546116c3d94773ac3f9a22618853fcbddf8de))
* **deps:** bump the ml-stack group with 3 updates ([#51](https://github.com/ernestomancebo/coolhunter/issues/51)) ([0b02d5f](https://github.com/ernestomancebo/coolhunter/commit/0b02d5f9065faeba7480ca4da7d39ee914085fc1))
* **deps:** bump the uv-minor-and-patch group with 7 updates ([#55](https://github.com/ernestomancebo/coolhunter/issues/55)) ([1409e8d](https://github.com/ernestomancebo/coolhunter/commit/1409e8df2e78a192de99cb332921b88f55e5eb1a))
* format the web app with Biome ([#60](https://github.com/ernestomancebo/coolhunter/issues/60)) ([ca72f9d](https://github.com/ernestomancebo/coolhunter/commit/ca72f9dedb61d369adaa320a5b8b46d84f3735eb))


### Continuous Integration

* add Dependabot, pin uv by digest and hold new releases for a week ([#44](https://github.com/ernestomancebo/coolhunter/issues/44)) ([1e05fac](https://github.com/ernestomancebo/coolhunter/commit/1e05fac48a91c3caf7cd68693e8029b2360454b5))

## [0.2.1](https://github.com/ernestomancebo/coolhunter/compare/v0.2.0...v0.2.1) (2026-12-18)


### Features

* publish the UCP agent profile for the Shopify catalog ([#36](https://github.com/ernestomancebo/coolhunter/issues/36)) ([c97d89e](https://github.com/ernestomancebo/coolhunter/commit/c97d89e12dc335bdfd8a868fdaa6c2974632a85d))


### Chores

* release 0.2.1 ([#38](https://github.com/ernestomancebo/coolhunter/issues/38)) ([d376943](https://github.com/ernestomancebo/coolhunter/commit/d3769435355e5ab0199849624638ceaefe1dcd98))


### Continuous Integration

* release chore and ci commits as patches ([#39](https://github.com/ernestomancebo/coolhunter/issues/39)) ([fcc165b](https://github.com/ernestomancebo/coolhunter/commit/fcc165b1032576ee918b14dfba413ccc9cad2585))

## [0.2.0](https://github.com/ernestomancebo/coolhunter/compare/v0.1.1...v0.2.0) (2026-12-14)


### Features

* add the landing page with waitlist and privacy notice ([#35](https://github.com/ernestomancebo/coolhunter/issues/35)) ([75a9904](https://github.com/ernestomancebo/coolhunter/commit/75a99044276e0dcda00fcf5b53a9ec374746b069))
* run the shopper on deepseek with luna as fallback ([#29](https://github.com/ernestomancebo/coolhunter/issues/29)) ([fa23601](https://github.com/ernestomancebo/coolhunter/commit/fa23601c8df882d14c4efd58035e662d76172573))

## [0.1.1](https://github.com/ernestomancebo/coolhunter/compare/v0.1.0...v0.1.1) (2026-12-13)


### Performance Improvements

* run the API beside the database and cut the round trips of a chat turn ([#26](https://github.com/ernestomancebo/coolhunter/issues/26)) ([1f998fc](https://github.com/ernestomancebo/coolhunter/commit/1f998fcc115be76894f3f1f47c44f240d9ba05bb))
