# Phase 2 — global candidate triage

373 global candidates; merge threshold 0.9.
Buckets: {'merge': 2, 'keep': 371}

No registry writes. Default is `keep` (no auto-assert of single-mention entities).

## merge proposals (2)

| type | candidate | mentions | nearest asserted | cos | reason |
|---|---|---:|---|---:|---|
| LegalAuthority | 47 C.F.R. § 90.353(c) (LegalAuthority) | 1 | 47 C.F.R. § 90.353(d) | 0.967 | cos=0.967 same type/numerics |
| Organization | Enterprise Wireless Alliance | 1 | Wireless Infrastructure Association | 0.904 | cos=0.904 same type/numerics |

## Keep (default)

| type | candidate | mentions | nearest asserted | cos |
|---|---|---:|---|---:|
| LegalAuthority | 10 U.S.C. § 2281 (Global Positioning System) | 1 | FCC Part 27 rules (47 CFR Part 27) | 0.53 |
| LegalAuthority | 47 C.F.R. § 15.19 | 1 | 47 C.F.R. § 90.353(d) | 0.797 |
| LegalAuthority | 47 C.F.R. § 15.247(f) and (g) | 1 | 47 C.F.R. § 90.353(d) | 0.808 |
| LegalAuthority | 47 C.F.R. § 9.19 | 1 | 47 C.F.R. § 90.361 | 0.923 |
| LegalAuthority | 47 CFR 25.216 | 1 | 47 CFR 1.1206(b) (Ex parte notification rule) | 0.812 |
| LegalAuthority | 47 CFR 25.285 | 1 | 47 CFR 1.1206(b) (Ex parte notification rule) | 0.794 |
| LegalAuthority | 47 CFR 25.287 | 1 | 47 CFR 1.1206(b) (Ex parte notification rule) | 0.8 |
| LegalAuthority | 47 CFR 27.53(c)(5) | 1 | 47 C.F.R. § 90.353(d) | 0.797 |
| LegalAuthority | 47 CFR 9.10(i)(2)(ii)(H) (E911 vertical/z-axis location accu | 1 | FCC Part 90 rules (47 CFR Part 90) | 0.811 |
| LegalAuthority | 47 CFR 90.1410 | 1 | 47 C.F.R. § 90.361 | 0.806 |
| LegalAuthority | 47 CFR 90.353 | 1 | 47 C.F.R. § 90.353(d) | 0.887 |
| LegalAuthority | 47 CFR 90.357 | 1 | 47 C.F.R. § 90.353(d) | 0.867 |
| LegalAuthority | 47 U.S.C. § 642(b)(2)(B)(ii)(I)(bb) | 1 | 47 CFR 1.1206(b) (Ex parte notification rule) | 0.757 |
| LegalAuthority | E-LABEL Act | 1 | International Traffic in Arms Regulations (ITAR, 2 | 0.55 |
| LegalAuthority | Executive Order 14192 | 1 | Executive Order 14267 | 0.976 |
| LegalAuthority | FCC 1996 CMRS Flexible Service Order | 1 | FCC Part 15 rules (47 CFR Part 15) | 0.67 |
| LegalAuthority | FCC 1999 Spectrum Policy Statement | 1 | FCC Part 90 rules (47 CFR Part 90) | 0.708 |
| LegalAuthority | FCC ATSC 1.0 simulcast (dual illumination) requirement | 1 | FCC Part 15 rules (47 CFR Part 15) | 0.577 |
| LegalAuthority | FCC April 2020 Ligado Order and Authorization | 1 | Executive Order 13905 (2020 PNT Resiliency) | 0.7 |
| LegalAuthority | FCC Enhanced 911 (E911) rules (47 CFR Part 9, Subpart E; Par | 1 | FCC Part 90 rules (47 CFR Part 90) | 0.768 |
| LegalAuthority | FCC OneWeb Ku-/Ka-Band Market Access Grant Amendment (LegalA | 1 | FCC Part 15 rules (47 CFR Part 15) | 0.505 |
| LegalAuthority | FCC Skylo Blanket License Grant (April 5, 2023) | 1 | Executive Order 14267 | 0.635 |
| LegalAuthority | Moving Ahead for Progress in the 21st Century Act (MAP-21) | 1 | Executive Order 13905 (2020 PNT Resiliency) | 0.532 |
| LegalAuthority | Space Policy Directive 7 | 1 | FCC Part 27 rules (47 CFR Part 27) | 0.574 |
| Organization | 3AM Innovations, Inc. | 1 | Silicon Laboratories Inc. | 0.753 |
| Organization | 6G@UT Wireless Networking and Communications Group | 1 | FCC Wireless Telecommunications Bureau | 0.639 |
| Organization | ABI Research (Organization) | 1 | Avery Dennison Corporation | 0.535 |
| Organization | Ad Hoc RAIN RFID Coalition | 1 | Morse Micro | 0.74 |
| Organization | Amazon | 1 | Avery Dennison Corporation | 0.797 |
| Organization | Anterix Inc. | 1 | Silicon Laboratories Inc. | 0.823 |
| Organization | Blooston, Mordkofsky, Dickens & Prendergast, LLP | 1 | Mayer Brown LLP | 0.571 |
| Organization | BlueConnect Partners (Organization) | 1 | LoRa Alliance | 0.735 |
| Organization | Boulder Regional Emergency Telephone Service Authority | 1 | Avery Dennison Corporation | 0.638 |
| Organization | Broadcom Inc. | 1 | Qualcomm Incorporated | 0.858 |
| Organization | California Fire Chiefs Association | 1 | Wireless Infrastructure Association | 0.716 |
| Organization | Castanet 5G LLC | 1 | 3rd Generation Partnership Project (3GPP) | 0.613 |
| Organization | CelesTrak | 1 | APEX | 0.72 |
| Organization | CesiumAstro | 1 | APEX | 0.764 |
| Organization | City of Springfield, Ohio Fire Rescue Division | 1 | Arlington County Fire Department | 0.539 |
| Organization | Coleago | 1 | Avery Dennison Corporation | 0.84 |
| Organization | Commerce Spectrum Management Advisory Committee | 1 | Wireless Infrastructure Association | 0.789 |
| Organization | Communications Security, Reliability, and Interoperability C | 1 | Iridium Communications Inc. | 0.716 |
| Organization | Convey911 | 1 | Morse Micro | 0.781 |
| Organization | Cybersecurity and Infrastructure Security Agency | 1 | U.S. Department of Homeland Security | 0.672 |
| Organization | DAO of FatherTime SDKP | 1 | Morse Micro | 0.707 |
| Organization | DLA Piper LLP (US) | 1 | Mayer Brown LLP | 0.746 |
| Organization | Delta Air Lines, Inc. | 1 | Itron, Inc. | 0.738 |
| Organization | Digi International Inc. | 1 | Silicon Laboratories Inc. | 0.848 |
| Organization | Edison Electric Institute | 1 | Neology, Inc. | 0.823 |
| Organization | Ericsson | 1 | Qualcomm Incorporated | 0.807 |
| Organization | European Commission Joint Research Centre | 1 | Wireless Infrastructure Association | 0.699 |
| Organization | European Union Agency for the Space Programme (EUSPA) | 1 | United States Space Force (USSF) | 0.617 |
| Organization | Eutelsat OneWeb | 1 | Iridium Communications Inc. | 0.761 |
| Organization | Facebook & LinkedIn (social/professional platforms) | 1 | LoRa Alliance | 0.513 |
| Organization | FirstNet (Organization) | 1 | Trinity Broadcasting Network | 0.587 |
| Organization | GSMA | 1 | Morse Micro | 0.698 |
| Organization | Garmin Ltd. | 1 | Silicon Laboratories Inc. | 0.786 |
| Organization | Generac Power Systems, Inc. | 1 | Johnson Controls, Inc. | 0.812 |
| Organization | Georgia State Road and Tollway Authority | 1 | E-ZPass Group | 0.723 |
| Organization | GitHub | 1 | APEX | 0.809 |
| Organization | Globalstar, Inc. | 1 | Iridium Communications Inc. | 0.771 |
| Organization | Golden Gate Bridge, Highway and Transportation District | 1 | Avery Dennison Corporation | 0.67 |
| Organization | Greenwood Telecommunications Consultants LLC | 1 | Morse Micro | 0.75 |
| Organization | HWG LLP | 1 | Cooley LLP | 0.686 |
| Organization | Homeland Security Operational Analysis Center (HSOAC) | 1 | U.S. Department of Homeland Security | 0.748 |
| Organization | IEEE Open Journal of Vehicular Technology | 1 | Open Technology Institute at New America & Public  | 0.732 |
| Organization | Illinois State Toll Highway Authority | 1 | E-ZPass Group | 0.738 |
| Organization | Impinj, Inc. (Organization) | 1 | Itron, Inc. | 0.856 |
| Organization | In-Q-Tel | 1 | Morse Micro | 0.805 |
| Organization | Information Technology Industry Council | 1 | Wireless Infrastructure Association | 0.828 |
| Organization | Institute of Navigation | 1 | oneNav, Inc. | 0.737 |
| Organization | International Civil Aviation Organization | 1 | International Telecommunication Union (ITU) | 0.808 |
| Organization | International Committee on Global Navigation Satellite Syste | 1 | International Telecommunication Union (ITU) | 0.768 |
| Organization | John A. Volpe National Transportation Systems Center | 1 | U.S. Department of Transportation | 0.643 |
| Organization | Landis+Gyr Group AG | 1 | Neology, Inc. | 0.726 |
| Organization | Ligado Networks | 1 | LoRa Alliance | 0.722 |
| Organization | Locata Corporation | 1 | Avery Dennison Corporation | 0.839 |
| Organization | Lockheed Martin | 1 | Avery Dennison Corporation | 0.784 |
| Organization | Louisville Metro Emergency Services | 1 | Wireless Infrastructure Association | 0.727 |
| Organization | MerlinTPS Corp | 1 | Morse Micro | 0.808 |
| Organization | MetCom, Inc. | 1 | Neology, Inc. | 0.804 |
| Organization | Motorola Solutions, Inc. | 1 | Silicon Laboratories Inc. | 0.838 |
| Organization | NENA: The 9-1-1 Association | 1 | Texas 9-1-1 Alliance | 0.652 |
| Organization | NRG Energy, Inc. | 1 | Neology, Inc. | 0.742 |
| Organization | National Aeronautics and Space Administration | 1 | United States Space Force (USSF) | 0.745 |
| Organization | National Nuclear Security Administration (NNSA) | 1 | Security Industry Association | 0.724 |
| Organization | National Science Foundation | 1 | Neology, Inc. | 0.692 |
| Organization | Nevada Department of Emergency Management | 1 | Fairfax County Department of Public Safety Communi | 0.575 |
| Organization | North American Aerospace Defense Command | 1 | FCC Space Bureau | 0.682 |
| Organization | Office of Commissioner Brent Khan... Gomez, Federal Communic | 1 | FCC Wireless Telecommunications Bureau | 0.695 |
| Organization | Office of the Chairman, Federal Communications Commission | 1 | Federal Communications Commission | 0.724 |
| Organization | Ohio State University | 1 | University of Texas at Austin | 0.807 |
| Organization | Open PNT Industry Alliance | 1 | LoRa Alliance | 0.847 |
| Organization | Oscilloquartz (Adtran) | 1 | Avery Dennison Corporation | 0.73 |
| Organization | Pennsylvania Turnpike Commission | 1 | Avery Dennison Corporation | 0.746 |
| Organization | Pericle Communications Company | 1 | Iridium Communications Inc. | 0.826 |
| Organization | Port Authority of New York and New Jersey | 1 | Avery Dennison Corporation | 0.674 |
| Organization | Progeny LMS, LLC | 1 | Neology, Inc. | 0.819 |
| Organization | Public Media Venture Group | 1 | Wireless Infrastructure Association | 0.785 |
| Organization | Public Policy Polling | 1 | Neology, Inc. | 0.711 |
| Organization | Public Safety Answering Points (PSAPs) | 1 | Fairfax County Department of Public Safety Communi | 0.689 |
| Organization | RTI International | 1 | International Telecommunication Union (ITU) | 0.766 |
| Organization | RadiSys, Corp. | 1 | APEX | 0.816 |
| Organization | Reagan Administration | 1 | Avery Dennison Corporation | 0.584 |
| Organization | Safran Trusted 4D | 1 | TrustPoint, Inc. | 0.747 |
| Organization | Signify | 1 | Morse Micro | 0.724 |
| Organization | Sinclair, Inc. | 1 | Itron, Inc. | 0.772 |
| Organization | Skylo Technologies, Inc. | 1 | Silicon Laboratories Inc. | 0.81 |
| Organization | SnapTrack, Inc. | 1 | TrustPoint, Inc. | 0.787 |
| Organization | Space-based Position, Navigation, and Timing Executive Commi | 1 | Space Exploration Holdings, LLC | 0.67 |
| Organization | Sprint Nextel Corporation | 1 | NextNav | 0.798 |
| Organization | Swift Navigation and RX Networks | 1 | Wireless Infrastructure Association | 0.713 |
| Organization | T-Mobile | 1 | CTIA - The Association for Wireless Innovation | 0.649 |
| Organization | Telecommunications Industry Association | 1 | Wireless Infrastructure Association | 0.866 |
| Organization | Telesaurus Holdings GB, LLC and Skybridge Spectrum Foundatio | 1 | Crest Hill Advisors LLC | 0.568 |
| Organization | Texas Instruments Incorporated | 1 | Silicon Laboratories Inc. | 0.832 |
| Organization | The Brattle Group | 1 | Avery Dennison Corporation | 0.759 |
| Organization | The MITRE Corporation | 1 | Avery Dennison Corporation | 0.827 |
| Organization | Trimble Inc. | 1 | Silicon Laboratories Inc. | 0.836 |
| Organization | Trinity Broadcasting Network R&D Lab | 1 | Trinity Broadcasting Network | 0.806 |
| Organization | U.S. Census Bureau | 1 | U.S. Chamber of Commerce | 0.788 |
| Organization | U.S. Coast Guard Navigation Center (NAVCEN) | 1 | United States Navy | 0.787 |
| Organization | U.S. Department of State | 1 | U.S. Department of Homeland Security | 0.792 |
| Organization | U.S. Geological Survey | 1 | U.S. Chamber of Commerce | 0.76 |
| Organization | U.S. Government Accountability Office (GAO) | 1 | U.S. Chamber of Commerce | 0.651 |
| Organization | U.S. Special Forces | 1 | U.S. Chamber of Commerce | 0.791 |
| Organization | United Airlines Holdings, Inc. | 1 | United States Air Force | 0.749 |
| Organization | United Nations Office for Outer Space Affairs (UNOOSA) | 1 | United States Space Force (USSF) | 0.667 |
| Organization | United States Army | 1 | United States Navy | 0.867 |
| Organization | United States Congress | 1 | United States Navy | 0.769 |
| Organization | University Transportation Center | 1 | APEX | 0.888 |
| Organization | Unstoppable Domains | 1 | Morse Micro | 0.754 |
| Organization | VIAVI Solutions, Inc. | 1 | Wireless Infrastructure Association | 0.719 |
| Organization | Viasat, Inc. (Inmarsat) | 1 | Iridium Communications Inc. | 0.715 |
| Organization | WISPA – The Association for Broadband Without Boundaries | 1 | Wireless Infrastructure Association | 0.655 |
| Organization | Wilkinson Barker Knauer, LLP | 1 | Mayer Brown LLP | 0.687 |
| Organization | Zebra Technologies Corporation (Organization) | 1 | Avery Dennison Corporation | 0.696 |
| Organization | Zenodo | 1 | APEX | 0.728 |
| Person | A. Mohammadi | 1 | Abdollah Homaifar | 0.673 |
| Person | Alison Martin | 1 | Gabrielle Roth | 0.805 |
| Person | Andrew Graff | 1 | Richard Rudd | 0.706 |
| Person | Andrew Hendrickson | 1 | Richard Rudd | 0.792 |
| Person | Bahman Badipour | 1 | David Brodian | 0.524 |
| Person | Bill Clinton | 1 | Richard Rudd | 0.657 |
| Person | Bobby Parmiter | 1 | Brendan Carr | 0.855 |
| Person | Brad Parkinson | 1 | Richard Rudd | 0.661 |
| Person | Brenda Boykin | 1 | Brendan Carr | 0.84 |
| Person | C. Sean Spivey | 1 | Richard Rudd | 0.717 |
| Person | Charlie Abraham | 1 | David Brodian | 0.771 |
| Person | Chris Young | 1 | Richard Rudd | 0.72 |
| Person | Coleman Bazelon | 1 | David Brodian | 0.798 |
| Person | Commissioner Gomez | 1 | Commissioner Starks | 0.852 |
| Person | David Furth | 1 | David Brodian | 0.887 |
| Person | David Hu | 1 | John Lockwood | 0.936 |
| Person | David McCord | 1 | David Brodian | 0.854 |
| Person | Deena Shetler | 1 | Russell Fox | 0.9 |
| Person | Dennis Akos | 1 | Avi Rosenthal | 0.772 |
| Person | Don Erickson | 1 | Edyael Casaperalta | 0.731 |
| Person | Donald J. Trump | 1 | Richard Rudd | 0.646 |
| Person | Donald Paul Smith | 1 | Richard Rudd | 0.666 |
| Person | Erin Boone | 1 | Russell Fox | 0.794 |
| Person | Erin Dozier | 1 | Russell Fox | 0.925 |
| Person | F. Owusu-Ambrose | 1 | John Lockwood | 0.676 |
| Person | Harsha Mudaliar | 1 | Harold Furchtgott-Roth | 0.675 |
| Person | Ira Keltz | 1 | Brendan Carr | 0.732 |
| Person | Jacob Parker | 1 | Jay Schwarz | 0.573 |
| Person | Jake Braunger | 1 | Edyael Casaperalta | 0.729 |
| Person | Jamison Prime (Person) | 1 | James Hofmann | 0.619 |
| Person | Jim Schlichting | 1 | Jay Schwarz | 0.855 |
| Person | Jim Williams | 1 | James Hofmann | 0.804 |
| Person | Joel Taubenblatt | 1 | John Lockwood | 0.9 |
| Person | John A. Prendergast | 1 | John Kim | 0.675 |
| Person | John Evanoff | 1 | John Lockwood | 0.896 |
| Person | John Plumb | 1 | John Kim | 0.74 |
| Person | John Raquet | 1 | John Kim | 0.667 |
| Person | Kara Leibin Azocar | 1 | Avi Rosenthal | 0.694 |
| Person | Linda Chang | 1 | Richard Rudd | 0.697 |
| Person | M. N. Mahmoud | 1 | Abdollah Homaifar | 0.712 |
| Person | Marco Rubio | 1 | Gabrielle Roth | 0.508 |
| Person | Matteo Luccio | 1 | Edyael Casaperalta | 0.695 |
| Person | Melissa Conway | 1 | Gabrielle Roth | 0.684 |
| Person | Michael Ha | 1 | Richard Rudd | 0.691 |
| Person | Michael Lewis | 1 | Richard Rudd | 0.805 |
| Person | Michael McGinley | 1 | John Lockwood | 0.812 |
| Person | Mickey Leibner | 1 | Brendan Carr | 0.783 |
| Person | Nathan Simington | 1 | John Lockwood | 0.774 |
| Person | Nicholas Oros | 1 | David Brodian | 0.657 |
| Person | Nigel Spinks | 1 | Edyael Casaperalta | 0.831 |
| Person | Nur uddin Javed | 1 | Harold Furchtgott-Roth | 0.705 |
| Person | P. Kebria | 1 | Brendan Carr | 0.709 |
| Person | PJ Wilkins | 1 | Richard Rudd | 0.655 |
| Person | Paroma Sanyal | 1 | Arpan Sura | 0.756 |
| Person | Qadeer Ahmed | 1 | Abdollah Homaifar | 0.69 |
| Person | R. Ahmari | 1 | Renee Gregory | 0.786 |
| Person | Rasoul Savafian | 1 | Edyael Casaperalta | 0.856 |
| Person | Rick Kaplan | 1 | Russell Fox | 0.893 |
| Person | Robert M. McDowell | 1 | Robert Lantz | 0.834 |
| Person | Robert Pavlak | 1 | Robert Lantz | 0.855 |
| Person | Robert Weller | 1 | Robert Lantz | 0.857 |
| Person | Ronald T. Repasi | 1 | Richard Rudd | 0.754 |
| Person | Samuel C. Morgan | 1 | Richard Rudd | 0.611 |
| Person | Stephen Duall | 1 | Richard Rudd | 0.838 |
| Person | Susan L. Uecker | 1 | Richard Rudd | 0.776 |
| Person | Tim McCarthy | 1 | John Lockwood | 0.855 |
| Person | V. Hemmati | 1 | Edyael Casaperalta | 0.777 |
| Person | W. Jeremy Morrison | 1 | Richard Rudd | 0.751 |
| Person | Wenkai Qin | 1 | Jay Schwarz | 0.73 |
| Person | William Burruss | 1 | Richard Rudd | 0.675 |
| Person | William Shelton | 1 | Richard Rudd | 0.602 |
| Person | Zacharias M. Komodromos | 1 | Edyael Casaperalta | 0.631 |
| Person | Zachary L. Clements | 1 | Howard W. Waltzman | 0.539 |
| Person | Zak Kassas | 1 | Brendan Carr | 0.647 |
| Proceeding | ET Docket Nos. 23-121 and 23-120 (WRC-19 Implementation) | 1 | RM-11989 (NextNav Petition for Rulemaking) | 0.715 |
| Proceeding | FCC Proceeding: Wireless E911 Location Accuracy Requirements | 1 | RM-11989 (NextNav Petition for Rulemaking) | 0.601 |
| Proceeding | FCC Supplemental Coverage from Space proceeding | 1 | FCC Proceeding: Promoting the Development of PNT T | 0.71 |
| Proceeding | GN Docket No. 16-142 | 1 | GN Docket Nos. 15-319 & 17-258 | 0.773 |
| Proceeding | GN Docket No. 25-133 (Delete, Delete, Delete) | 1 | GN Docket Nos. 15-319 & 17-258 | 0.926 |
| Proceeding | ICFS File No. SAT-LOA-20230711-00165 (Xona Space Systems) | 1 | GN Docket Nos. 15-319 & 17-258 | 0.5 |
| Proceeding | MD Docket No. 24-85 (Space and Earth Station Regulatory Fees | 1 | RM-11989 (NextNav Petition for Rulemaking) | 0.571 |
| Proceeding | NTIA Docket No. 2024-0005 | 1 | GN Docket Nos. 15-319 & 17-258 | 0.743 |
| Proceeding | NextNav Petition for Rulemaking (15 MHz reallocation for ter | 1 | RM-11989 (NextNav Petition for Rulemaking) | 0.743 |
| Proceeding | Notice of Inquiry, WT Docket No. 25-110 | 1 | GN Docket Nos. 15-319 & 17-258 | 0.724 |
| Proceeding | RM-11765 (RTCA Petition for Rulemaking, Part 80 Maritime Ser | 1 | RM-11989 (NextNav Petition for Rulemaking) | 0.75 |
| Proceeding | RM-11785 (Petition for Rulemaking) | 1 | RM-11989 (NextNav Petition for Rulemaking) | 0.716 |
| SpectrumBand | 1525-1559 MHz (MSS downlink) | 1 | 1559-1610 MHz (RNSS allocation) | 0.798 |
| SpectrumBand | 1559-1605 MHz | 1 | 1559-1610 MHz (RNSS allocation) | 0.821 |
| SpectrumBand | 1610-1660 MHz (L-band MSS uplink) | 1 | 1559-1610 MHz (RNSS allocation) | 0.77 |
| SpectrumBand | 1626.5-1660.5 MHz (MSS earth-to-space) | 1 | GPS L1 (1575.42 MHz) | 0.743 |
| SpectrumBand | 1627.5-1637.5 MHz | 1 | 1559-1610 MHz (RNSS allocation) | 0.863 |
| SpectrumBand | 1646.5-1656.5 MHz | 1 | 1559-1610 MHz (RNSS allocation) | 0.87 |
| SpectrumBand | 2.4 GHz ISM band | 1 | GPS L1 (1575.42 MHz) | 0.789 |
| SpectrumBand | 2.4 GHz and 5 GHz Wi-Fi bands | 1 | GPS L1 (1575.42 MHz) | 0.772 |
| SpectrumBand | 2.5 GHz mid-band (2496–2690 MHz) | 1 | GPS L1 (1575.42 MHz) | 0.77 |
| SpectrumBand | 25 MHz receiver capture bandwidth | 1 | GPS L1 (1575.42 MHz) | 0.721 |
| SpectrumBand | 3GPP NTN band n255 (1980-1990 MHz uplink / 2170-2180 MHz dow | 1 | NextNav proposed 15 MHz block (902-907 MHz uplink  | 0.7 |
| SpectrumBand | 5.850-5.925 GHz band | 1 | 902-928 MHz | 0.806 |
| SpectrumBand | 6 GHz band (5925-7125 MHz) | 1 | 1559-1610 MHz (RNSS allocation) | 0.818 |
| SpectrumBand | 700 MHz – 3 GHz (cellular spectrum requested for prioritized | 1 | C-band (3.7-4.2 GHz) | 0.833 |
| SpectrumBand | 800 MHz band (public safety rebanding) | 1 | 902-928 MHz | 0.757 |
| SpectrumBand | 902-904 MHz and 909.75-921.25 MHz (US NM-LMS tolling sub-ban | 1 | 902-907 MHz and 918-928 MHz (Lower 900 MHz segment | 0.848 |
| SpectrumBand | 902-907 MHz (Lower 900 MHz sub-block) | 1 | 907-918 MHz Duplex Gap (Lower 900 MHz) | 0.871 |
| SpectrumBand | 908-916 MHz (Lower 900 MHz sub-band) | 1 | 907-918 MHz Duplex Gap (Lower 900 MHz) | 0.892 |
| SpectrumBand | 912-920 MHz (Lower 900 MHz sub-band) | 1 | 902-928 MHz | 0.903 |
| SpectrumBand | 917-928 MHz (SpectrumBand) | 1 | 907-918 MHz Duplex Gap (Lower 900 MHz) | 0.884 |
| SpectrumBand | 918-928 MHz (Upper Lower-900 MHz sub-block) | 1 | 907-918 MHz Duplex Gap (Lower 900 MHz) | 0.81 |
| SpectrumBand | AWS-3 (1.695-2.2 GHz / 1.7-2.2 GHz) | 1 | 907-918 MHz Duplex Gap (Lower 900 MHz) | 0.798 |
| SpectrumBand | B2a | 1 | L5 band (1164-1215 MHz) | 0.576 |
| SpectrumBand | Below-1-GHz (sub-1 GHz) spectrum | 1 | GPS L1 (1575.42 MHz) | 0.764 |
| SpectrumBand | E5a | 1 | L5 band (1164-1215 MHz) | 0.581 |
| SpectrumBand | Ku-band (10.7-12.7 GHz) | 1 | C-band (3.7-4.2 GHz) | 0.738 |
| SpectrumBand | L-band | 1 | L5 band (1164-1215 MHz) | 0.778 |
| SpectrumBand | L1 signal | 1 | L5 band (1164-1215 MHz) | 0.732 |
| SpectrumBand | L1C/A | 1 | L5 band (1164-1215 MHz) | 0.719 |
| SpectrumBand | LTE Band 12 (729-746 MHz) | 1 | GPS L1 (1575.42 MHz) | 0.779 |
| SpectrumBand | M-LMS licenses/sub-band (Lower 900 MHz, 902-928 MHz) | 1 | 902-928 MHz | 0.906 |
| SpectrumBand | Non-M-LMS licenses/sub-band (Lower 900 MHz, 902-928 MHz) | 1 | 902-928 MHz | 0.868 |
| SpectrumBand | OneWeb 230.4 MHz downlink channel bandwidth | 1 | NextNav proposed 15 MHz block (902-907 MHz uplink  | 0.805 |
| SpectrumBand | OneWeb downlink channels at 11.075, 11.325, 11.575 GHz | 1 | NextNav proposed 15 MHz block (902-907 MHz uplink  | 0.796 |
| SpectrumBand | Starlink 240 MHz Ku-band downlink bandwidth | 1 | GPS L1 (1575.42 MHz) | 0.732 |
| SpectrumBand | Starlink channel 6 at 12.075 GHz | 1 | GPS L1 (1575.42 MHz) | 0.797 |
| SpectrumBand | TV broadcast bands (VHF/UHF, 54–68 MHz and 470–608 MHz) | 1 | 907-918 MHz Duplex Gap (Lower 900 MHz) | 0.777 |
| SpectrumBand | VHF Band (30–300 MHz) | 1 | C-band (3.7-4.2 GHz) | 0.737 |
| Standard | 3GPP 5G New Radio (NR) Standard | 1 | ATSC 3.0 (Next Gen TV standard) | 0.621 |
| Standard | 3GPP Release 19 | 1 | ATSC 3.0 (Next Gen TV standard) | 0.607 |
| Standard | 3GPP TR 36.843 (LTE Device-to-Device / Proximity Services st | 1 | ATSC 3.0 (Next Gen TV standard) | 0.602 |
| Standard | 3GPP TR 36.872 (Small Cell Enhancements for E-UTRA and E-UTR | 1 | ATSC 3.0 (Next Gen TV standard) | 0.611 |
| Standard | 3GPP TR 38.901 (Study on channel model for frequencies from  | 1 | ATSC 3.0 (Next Gen TV standard) | 0.603 |
| Standard | 3GPP TS 38.104 (NR Base Station Radio Transmission and Recep | 1 | ATSC 3.0 (Next Gen TV standard) | 0.678 |
| Standard | 3GPP TS 38.213 and TS 38.331 (NR physical-layer control proc | 1 | ITU-R P.2109 | 0.608 |
| Standard | 3GPP TS 38.305 (Stage 2 functional specification of User Equ | 1 | ATSC 3.0 (Next Gen TV standard) | 0.638 |
| Standard | 3GPP sub-1 GHz 10 MHz base station emission mask | 1 | FCC Part 15 Rules | 0.6 |
| Standard | 47 CFR Part 80 (FCC Maritime Services Rules) | 1 | FCC Part 15 Rules | 0.793 |
| Standard | ASTM v6 tolling protocol | 1 | Part 15 interference safe harbor | 0.567 |
| Standard | ATSC 1.0 (Advanced Television Systems Committee 1.0 standard | 1 | ATSC 3.0 (Next Gen TV standard) | 0.832 |
| Standard | CalTrans Title 21 tolling protocol | 1 | ITU-R M.2039 | 0.575 |
| Standard | ERC-1155 | 1 | Part 15 interference safe harbor | 0.585 |
| Standard | FAA Technical Standard Orders (TSO) | 1 | Part 15 interference safe harbor | 0.64 |
| Standard | FCC 2016 Network Resiliency Principles | 1 | ITU-R M.2039 | 0.6 |
| Standard | FCC Broadband Data Collection (Standard) | 1 | FCC Part 15 Rules | 0.64 |
| Standard | FCC E911 20-meter accuracy standard (68% confidence) | 1 | ITU-R M.2039 | 0.585 |
| Standard | FCC E911 50-meter accuracy standard | 1 | FCC Part 15 Rules | 0.615 |
| Standard | FCC Knowledge Database (KDB) guidance | 1 | FCC Part 15 Rules | 0.513 |
| Standard | FCC Section 25.115 (Receive-Only Earth Station Operation / F | 1 | FCC Part 15 Rules | 0.75 |
| Standard | FTP License Token ID 2 (Individual/AI Use) | 1 | ITU-R M.2039 | 0.505 |
| Standard | IEEE 2857 | 1 | ITU-R Report F.2472 | 0.718 |
| Standard | IEEE Std 802.15.4 | 1 | IEEE Std 802.11ah | 0.757 |
| Standard | ISO 10374 (ATA container tag air interface) | 1 | ATSC 3.0 (Next Gen TV standard) | 0.541 |
| Standard | ISO/IEC 18000-63 (ISO 18000-6C / GS1 Gen2 UHF) | 1 | ITU-R P.2109 | 0.522 |
| Standard | ITU Radio Regulation No. 21.18 | 1 | ITU-R P.2109 | 0.686 |
| Standard | ITU Resolution 609 (Rev. WRC-03) | 1 | ITU-R P.2109 | 0.613 |
| Standard | ITU-R M.1903 | 1 | ITU-R M.2039 | 0.86 |
| Standard | ITU-R M.2292 | 1 | ITU-R M.2039 | 0.874 |
| Standard | ITU-R Rec. F.1336-4 (antenna radiation patterns for land mob | 1 | FCC Part 15 Rules | 0.673 |
| Standard | ITU-R Report M.2241 | 1 | ITU-R P.2109 | 0.797 |
| Standard | LoRaWAN Specification 1.0 | 1 | IEEE Std 802.11ah | 0.67 |
| Standard | M-LMS Service Rules | 1 | FCC Part 15 Rules | 0.635 |
| Standard | Non-multilateration location monitoring systems (NM-LMS) | 1 | ITU-R M.2039 | 0.558 |
| Standard | RTCA DO-235C | 1 | Part 15 interference safe harbor | 0.636 |
| Standard | SeGo tolling protocol | 1 | ITU-R Report F.2472 | 0.62 |
| Standard | TDM (Time Division Multiplexing) tolling protocol | 1 | ITU-R M.2039 | 0.482 |
| Standard | TIA TSB-88 | 1 | IEEE Std 802.11ah | 0.546 |
| Standard | TIA strong signal interference procedure and thresholds | 1 | FCC Part 15 Rules | 0.591 |
| Standard | WGS-84 ellipsoid / geodetic reference system | 1 | ITU-R Report F.2472 | 0.489 |
| Standard | WRC-15 Decision/Resolution on Global Flight Tracking | 1 | FCC Part 15 Rules | 0.515 |
| Standard | WRC-19 Final Acts (Sharm el-Sheikh, 2019) | 1 | Part 15 interference safe harbor | 0.611 |
| Technology | 5G NR macrocell | 1 | 5G NR | 0.735 |
| Technology | 5G deployments | 1 | 5G NR | 0.748 |
| Technology | 5G out-of-band emissions (Technology) | 1 | 5G NR | 0.711 |
| Technology | 5G signals | 1 | 5G NR | 0.701 |
| Technology | ATSC BPS | 1 | ATSC 3.0 | 0.743 |
| Technology | Airplane Mode | 1 | Z-Wave | 0.712 |
| Technology | Assured Positioning, Navigation, and Timing (A-PNT) | 1 | Positioning, Navigation, and Timing (PNT) | 0.77 |
| Technology | Automatic Identification System (AIS) | 1 | LoRaWAN | 0.682 |
| Technology | Automatic Vehicle Identification (AVI) | 1 | Visual Inertial Navigation Systems | 0.522 |
| Technology | Blockchain timestamping / SHA-256 hash pointer | 1 | LoRaWAN | 0.657 |
| Technology | Cellular networks | 1 | Cellular PNT | 0.785 |
| Technology | Cellular-based positioning | 1 | Cellular PNT | 0.814 |
| Technology | Chainlink Oracle | 1 | LoRaWAN | 0.693 |
| Technology | Dedicated Short-Range Communications (DSRC) | 1 | Mobile Satellite Service Direct-to-Device (D2D) | 0.692 |
| Technology | Digital Television (DTV) Receivers | 1 | LoRaWAN | 0.629 |
| Technology | Electronic tolling protocols (TDM, 6C, SeGo) | 1 | Electronic tolling | 0.715 |
| Technology | European Geostationary Navigation Overlay Service (EGNOS) | 1 | Global Navigation Satellite Systems (GNSS) | 0.629 |
| Technology | Fused LEO GNSS (Technology) | 1 | Low Earth Orbit (LEO) satellites | 0.789 |
| Technology | GNSS-free PNT | 1 | Global Navigation Satellite Systems (GNSS) | 0.69 |
| Technology | GPS III | 1 | eLoran | 0.767 |
| Technology | GPS IIIF | 1 | eLoran | 0.737 |
| Technology | GPS L5 civil signal | 1 | eLoran | 0.695 |
| Technology | GPS control segment | 1 | eLoran | 0.609 |
| Technology | GPS/GNSS receivers | 1 | Global Navigation Satellite Systems (GNSS) | 0.74 |
| Technology | Global Flight Tracking | 1 | Global Navigation Satellite Systems (GNSS) | 0.657 |
| Technology | Gyroscope | 1 | Z-Wave | 0.692 |
| Technology | Inertial Navigation System (INS) / inertial-based A-PNT | 1 | Global Navigation Satellite Systems (GNSS) | 0.636 |
| Technology | Inertial measurement unit (IMU) | 1 | Cellular PNT | 0.557 |
| Technology | InterPlanetary File System (IPFS) | 1 | LoRaWAN | 0.561 |
| Technology | L-band MSS IoT services | 1 | LoRaWAN | 0.713 |
| Technology | LTE (4G) | 1 | 5G NR | 0.706 |
| Technology | Listen-before-talk and carrier sensing | 1 | LoRaWAN | 0.661 |
| Technology | Locata beacon-based PNT | 1 | LoRaWAN | 0.797 |
| Technology | Loran | 1 | eLoran | 0.88 |
| Technology | Lower Microwave Service systems | 1 | LoRaWAN | 0.738 |
| Technology | M-code (GPS military signal) | 1 | eLoran | 0.689 |
| Technology | Metropolitan Beacon System (MBS) | 1 | Wi-SUN | 0.69 |
| Technology | NAVSYS PNT as a Service | 1 | oneNav L5-direct | 0.753 |
| Technology | Next-generation emergency event tools | 1 | NextNav 5G NR-based 3D PNT Service | 0.664 |
| Technology | NextNav terrestrial PNT service (900 MHz backup to GPS) | 1 | TerraPoiNT | 0.794 |
| Technology | NextNav z-axis (vertical) positioning capabilities | 1 | NextNav 5G NR-based 3D PNT Service | 0.775 |
| Technology | Non-Geostationary Satellite Orbit (NGSO) Systems | 1 | Global Navigation Satellite Systems (GNSS) | 0.675 |
| Technology | Nuclear Detonation Detection System (GPS NUDSS) | 1 | Global Navigation Satellite Systems (GNSS) | 0.738 |
| Technology | OneWeb Ku-band Downlink Signal (Technology) | 1 | oneNav L5-direct | 0.599 |
| Technology | OpenAI-integrated ledger systems | 1 | LoRaWAN | 0.741 |
| Technology | Polygon Mainnet | 1 | LoRaWAN | 0.755 |
| Technology | Quasi-Zenith Satellite System (QZSS) | 1 | Z-Wave | 0.561 |
| Technology | Radionavigation-Satellite Service (RNSS) constellation | 1 | Global Navigation Satellite Systems (GNSS) | 0.742 |
| Technology | Real-Time Kinematic (RTK) positioning | 1 | Positioning Reference Signal (PRS) | 0.685 |
| Technology | Red light preemption (Technology) | 1 | Open road tolling | 0.484 |
| Technology | RedCap, NB-IoT, and LTE-M (cellular IoT device classes) | 1 | LoRaWAN | 0.677 |
| Technology | Selective Availability | 1 | LoRaWAN | 0.724 |
| Technology | Speedometer | 1 | eLoran | 0.618 |
| Technology | Starlink Ku-band Downlink Signal (Technology) | 1 | Low Earth Orbit (LEO) satellites | 0.658 |
| Technology | T-Mobile 2.5 GHz mid-band 5G | 1 | 5G NR | 0.737 |
| Technology | TimeSeal | 1 | Z-Wave | 0.73 |
| Technology | Traditional GNSS | 1 | Global Navigation Satellite Systems (GNSS) | 0.77 |
| Technology | TrustPoint C-band LEO PNT constellation | 1 | LoRaWAN | 0.781 |
| Technology | Verizon C-band deployment | 1 | Z-Wave | 0.753 |
| Technology | Visual / vision recognition positioning | 1 | Visual Inertial Navigation Systems | 0.773 |
| Technology | Wi-Fi CERTIFIED Location | 1 | LoRaWAN | 0.767 |
| Technology | Wide Area Augmentation System (WAAS) | 1 | LoRaWAN | 0.616 |
| Technology | Wireless E911 | 1 | Cellular PNT | 0.747 |
| Technology | XONA LEO positioning system | 1 | LEO positioning systems | 0.759 |
| Technology | fathertimesdkp.blockchain | 1 | LoRaWAN | 0.663 |
| Technology | nationwide full-power 5G wireless broadband network | 2 | LoRaWAN | 0.736 |
