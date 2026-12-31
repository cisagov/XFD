"""Generate all available charts to visualize current implementations."""

from pathlib import Path
from was_reports.reporting.chart_renderer import (
    render_owasp_graph,
    render_group_graph,
    render_fixed_donut,
    render_age_histogram,
    render_monthly_trend,
)

# Create output directory
output_dir = Path("/tmp/was_charts_demo")
output_dir.mkdir(exist_ok=True)

print("Generating all available WAS charts...")

# 1. OWASP Graph (simple bar chart with totals)
# Keys must match OWASP_LABELS.values()
owasp_counts = {
    "Broken Access Control": 28,
    "Security Misconfiguration": 14,
    "Software Supply Chain Failures": 71,
    "Cryptographic Failures": 11,
    "Injection": 20,
    "Insecure Design": 35,
    "Authentication Failures": 25,
    "Software or Data Integrity Failures": 9,
    "Security Logging and Alerting Failures": 20,
    "Mishandling of Exceptional Conditions": 4,
}
owasp_path = render_owasp_graph(owasp_counts, output_dir / "1_owasp_graph.png")
print(f"✓ OWASP Graph: {owasp_path}")

# 2. Group Graph (pie chart)
# Keys must match GROUP_LABELS.values()
group_counts = {
    "Path Disclosure": 45,
    "Information Disclosure": 32,
    "Cross-Site Scripting": 28,
    "Burp": 15,
    "SQL Injection": 12,
    "Bugcrowd": 8,
}
group_path = render_group_graph(group_counts, output_dir / "2_group_graph.png")
print(f"✓ Group Graph: {group_path}")

# 3. Fixed Donut (percentage donut)
donut_path = render_fixed_donut(42, 137, output_dir / "3_fixed_donut.png")
print(f"✓ Fixed Donut: {donut_path}")

# 4. Age Histogram (stacked histogram by severity)
ages = [
    10, 15, 20, 25, 30, 35, 40, 50, 60, 100, 150, 200, 300, 500, 1000, 1200, 1400,
    12, 18, 22, 28, 32, 38, 45, 55, 65, 110, 160, 210, 310, 510, 1010, 1210, 1410,
    8, 12, 16, 24, 28, 36, 42, 52, 62, 108, 158, 208, 308, 508, 1008, 1208, 1408,
    5, 10, 15, 20, 25, 30, 35, 40, 50, 100, 150, 200, 300, 500, 1000, 1200, 1400,
    3, 7, 11, 14, 18, 22, 26, 30, 35, 50, 100, 150, 200, 300, 500, 1000, 1420,
]
severities = ["1"] * 17 + ["2"] * 17 + ["3"] * 17 + ["4"] * 17 + ["5"] * 17
histogram_path = render_age_histogram(ages, severities, output_dir / "4_age_histogram.png")
print(f"✓ Age Histogram: {histogram_path}")

# 5. Monthly Trend (stacked area chart)
fixed_monthly = {
    "January 2026": 10,
    "February 2026": 15,
    "March 2026": 22,
    "April 2026": 28,
    "May 2026": 35,
    "June 2026": 42,
}
vulnerabilities_monthly = {
    "January 2026": 50,
    "February 2026": 48,
    "March 2026": 45,
    "April 2026": 42,
    "May 2026": 38,
    "June 2026": 35,
}
monthly_path = render_monthly_trend(
    fixed_monthly, vulnerabilities_monthly, output_dir / "5_monthly_trend.png"
)
print(f"✓ Monthly Trend: {monthly_path}")

print(f"\nAll charts generated in: {output_dir}")
print("\nChart Summary:")
print("1. OWASP Graph - Simple horizontal bar chart (totals by OWASP category)")
print("2. Group Graph - Pie chart (vulnerability distribution by group)")
print("3. Fixed Donut - Donut chart (percentage of fixed vulnerabilities)")
print("4. Age Histogram - Stacked histogram (vulnerability age by severity)")
print("5. Monthly Trend - Stacked area chart (fixed vs total vulnerabilities over time)")
