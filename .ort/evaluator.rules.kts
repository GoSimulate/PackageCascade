val extraAllowedLicencesFile = java.io.File("/project/.ort/extra-allowed-licences.txt")
val extraAllowedLicences = if (extraAllowedLicencesFile.exists()) {
    extraAllowedLicencesFile.readLines().map { it.trim() }.filter { it.isNotEmpty() }.toSet()
} else {
    emptySet()
}

val allowedLicences = (setOf(
    "MIT",
    "Apache-2.0",
    "BSD-2-Clause",
    "BSD-3-Clause",
    "ISC",
    "LicenseRef-GoSim-Proprietary"
) + extraAllowedLicences).map { it.toSpdx() as SpdxSingleLicenseExpression }.toSet()

// TUnit pulls this test-only coverage tool into the template. Microsoft .NET
// Library terms permit development and testing, but it is not an SPDX licence.
// Allow all versions of this exact package in test projects without individual version review.
// Terms reviewed: https://www.nuget.org/packages/Microsoft.Testing.Extensions.CodeCoverage/18.10.0/license

// These Microsoft .NET Library terms allow development and testing.
// Keep this exact licence in test projects: https://scancode-licensedb.aboutcode.org/ms-net-library-2019-06.html
val testOnlyDotNetLibraryLicence = "LicenseRef-scancode-ms-net-library-2019-06"

fun PackageRule.LicenseRule.isOutsideAllowlist(isTestProject: Boolean) = object : RuleMatcher {
    override val description = "isOutsideAllowlist($license)"
    override fun matches() = license !in allowedLicences &&
        !(isTestProject && license.toString() == testOnlyDotNetLibraryLicence)
}

val licenceRules = ruleSet(ortResult, licenseInfoResolver, resolutionProvider) {
    dependencyRule("UNAPPROVED_PACKAGE_LICENCE") {
        require {
            -isExcluded()
        }

        // ORT also visits the repository's project entries, which are not consumed packages.
        val isTestProject = project.id.name.substringAfterLast('/').contains(".Tests.")
        val isReviewedTestCoverage = isTestProject && pkg.metadata.id.let {
            it.type == "NuGet" && it.namespace == "Microsoft.Testing" && it.name == "Extensions.CodeCoverage"
        }
        if (pkg.metadata.id.type == "NuGet" && pkg.metadata.id.version.isNotEmpty() &&
            !isReviewedTestCoverage
        ) {
            if (pkg.metadata.declaredLicensesProcessed.spdxExpression == null &&
                !hasConcludedLicense().matches() &&
                getEffectiveLicense(LicenseView.ONLY_DETECTED) == null
            ) {
                error(
                    "No recognised licence was declared, concluded or detected for ${pkg.metadata.id.toCoordinates()}.",
                    "Review the package licence and record a justified exception before approving it."
                )
            }

            licenseRule("UNAPPROVED_PACKAGE_LICENCE", LicenseView.CONCLUDED_OR_DECLARED_OR_DETECTED) {
                require {
                    -isExcluded()
                    +isOutsideAllowlist(isTestProject)
                }

                error(
                    "The licence $license for ${pkg.metadata.id.toCoordinates()} is outside the approved allowlist.",
                    "Review the licence before adding it to the allowlist or record a justified exception."
                )
            }
        }
    }
}

ruleViolations += licenceRules.violations
