# Phase 1 cleanup — registry

Canonicals: 1093 -> 1092
Bundles/resolutions updated: 42/50

## Renamed (type-suffix -> clean)

| old id | new id | old name | kept name | status | source |
|---|---|---|---|---|---|
| `technology:global-positioning-system-gps-technology` | `technology:global-positioning-system-gps` | Global Positioning System (GPS) (Technology) | Global Positioning System (GPS) | asserted | cleanup:phase1 |
| `technology:radio-frequency-identification-rfid-technology` | `technology:radio-frequency-identification-rfid` | Radio Frequency Identification (RFID) (Technology) | Radio Frequency Identification (RFID) | asserted | cleanup:phase1 |
| `organization:mintz-organization` | `organization:mintz` | Mintz (Organization) | Mintz | asserted | cleanup:phase1 |
| `person:russell-fox-person` | `person:russell-fox` | Russell Fox (Person) | Russell Fox | asserted | cleanup:phase1 |
| `technology:iridium-satellite-time-and-location-technology` | `technology:iridium-satellite-time-and-location` | Iridium Satellite Time and Location (Technology) | Iridium Satellite Time and Location | asserted | cleanup:phase1 |

## Merged

| old id | old name | into | aliases added |
|---|---|---|---|
| `technology:positioning-navigation-and-timing-services` | Positioning, navigation, and timing services | `technology:positioning-navigation-and-timing-pnt` | Positioning, navigation, and timing services, Positioning, Navigation, and Timing |

## Bundle-only reconciliations (graph IDs re-pointed; no registry row)

| old id | into | aliases |
|---|---|---|
| `technology:positioning-navigation-and-timing` | `technology:positioning-navigation-and-timing-pnt` | Positioning, Navigation, and Timing |
| `technology:iridium-satellite-time-and-location-stl` | `technology:iridium-satellite-time-and-location` | Iridium Satellite Time and Location (STL) |

## Promoted

| id | old status | new status | source |
|---|---|---|---|
| `proceeding:wt-docket-no-25-110` | needs_review | asserted | promoted:review |

## Retained as distinct concept (no assert)

| id | subtype | status |
|---|---|---|
| `technology:nationwide-full-power-5g-wireless-broadband-network` | Network | needs_review |

The nationwide 5G network is an umbrella technology class (AT&T, T-Mobile, Verizon), distinct from `technology:nextnav-5g-nr-based-3d-pnt-service`. Its current mentions are NextNav-specific and should be re-resolved in Phase 2.

