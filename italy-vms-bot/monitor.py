"""Playwright-based monitor: navigates the italyvms.com multi-step form
and extracts available appointment dates from the calendar."""

import logging
from playwright.async_api import async_playwright, Page
from playwright.async_api import TimeoutError as PlaywrightTimeout

import config
import form_data

logger = logging.getLogger(__name__)

STEP_TIMEOUT = 30_000  # ms


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _wait_and_click(page: Page, selector: str, timeout: int = STEP_TIMEOUT):
    """Wait for an element, scroll it into view, then click."""
    el = page.locator(selector)
    await el.wait_for(state="visible", timeout=timeout)
    await el.scroll_into_view_if_needed()
    await el.click()


async def _fill_field(page: Page, name: str, value: str):
    """Fill an input/textarea by its name attribute."""
    loc = page.locator(f'[name="{name}"]')
    await loc.wait_for(state="attached", timeout=STEP_TIMEOUT)
    tag = await loc.evaluate("el => el.tagName.toLowerCase()")
    if tag == "select":
        await loc.select_option(value)
    elif tag in ("input", "textarea"):
        input_type = await loc.get_attribute("type") or "text"
        if input_type == "checkbox":
            if not await loc.is_checked():
                await loc.check()
        elif input_type == "radio":
            await page.locator(f'[name="{name}"][value="{value}"]').check()
        else:
            await loc.fill(value)
    else:
        await loc.fill(value)


async def _click_next(page: Page):
    """Click the 'Next' / submit button and wait for navigation."""
    # The form uses input[type=submit] or button with value "Next"
    submit = page.locator(
        'input[type="submit"], button[type="submit"]'
    ).last
    await submit.wait_for(state="visible", timeout=STEP_TIMEOUT)
    await submit.click()
    # Wait for next page to load
    await page.wait_for_load_state("networkidle", timeout=STEP_TIMEOUT)


async def _check_validation_error(page: Page, step_name: str):
    """Check if the page shows a validation error after submit."""
    # Look for common error indicators
    error_el = page.locator(".error, .alert-danger, .validation-error, .err")
    count = await error_el.count()
    if count > 0:
        texts = []
        for i in range(count):
            texts.append(await error_el.nth(i).inner_text())
        error_msg = "; ".join(texts)
        logger.error("Validation error at step '%s': %s", step_name, error_msg)
        raise RuntimeError(f"Validation error at step '{step_name}': {error_msg}")


async def _fill_required_fields_dynamically(page: Page):
    """Find all required fields (check='z') on the current step
    and fill them with minimal valid values if still empty."""
    # Fields marked with check="z" are mandatory
    required = page.locator('[check="z"]')
    count = await required.count()
    for i in range(count):
        el = required.nth(i)
        name = await el.get_attribute("name")
        if not name:
            continue

        tag = await el.evaluate("el => el.tagName.toLowerCase()")
        input_type = (await el.get_attribute("type") or "text").lower()

        # Skip if already filled
        if tag == "select":
            current = await el.evaluate("el => el.value")
            if current and current != "" and current != "0":
                continue
            # Pick the second option (first is usually placeholder)
            options = await el.evaluate(
                "el => Array.from(el.options).map(o => o.value).filter(v => v && v !== '')"
            )
            if options:
                value = form_data.ADDITIONAL_DEFAULTS.get(name, options[0])
                await el.select_option(value)
        elif tag in ("input", "textarea"):
            if input_type == "checkbox":
                if not await el.is_checked():
                    await el.check()
            elif input_type == "radio":
                # Check if any radio in group is selected
                group = page.locator(f'[name="{name}"]')
                is_any_checked = await group.evaluate_all(
                    "els => els.some(e => e.checked)"
                )
                if not is_any_checked:
                    await group.first.check()
            else:
                current = await el.input_value()
                if not current.strip():
                    default = form_data.ADDITIONAL_DEFAULTS.get(name, "-")
                    await el.fill(default)


# ---------------------------------------------------------------------------
# Step handlers
# ---------------------------------------------------------------------------

async def _step1_beginning(page: Page):
    """Step 1: Center, visa type, number of persons, email, checkboxes."""
    logger.info("Step 1: Beginning")
    visa_code = form_data.VISA_TYPES.get(config.VISA_TYPE, "13")

    await _fill_field(page, "center", form_data.CENTER_MOSCOW)
    await _fill_field(page, "vtype", visa_code)
    await _fill_field(page, "num_of_person", config.NUM_PERSONS)
    await _fill_field(page, "email", config.APPLICANT_EMAIL)
    await _fill_field(page, "pers_info", "1")   # checkbox
    await _fill_field(page, "mobil_info", "1")   # checkbox
    await _click_next(page)
    await _check_validation_error(page, "Beginning")


async def _step2_processing_time(page: Page):
    """Step 2: Processing time notice — accept and continue."""
    logger.info("Step 2: Processing time notice")
    await _fill_field(page, "process_accept", "1")
    await _click_next(page)
    await _check_validation_error(page, "Processing time")


async def _step3_center_notice(page: Page):
    """Step 3: Center notice — accept and continue."""
    logger.info("Step 3: Center notice")
    await _fill_field(page, "center_accept", "1")
    await _click_next(page)
    await _check_validation_error(page, "Center notice")


async def _step4_trip_dates(page: Page):
    """Step 4: Dates of trip."""
    logger.info("Step 4: Trip dates")
    await _fill_field(page, "s_date", config.TRIP_START)
    await _fill_field(page, "f_date", config.TRIP_END)
    await _click_next(page)
    await _check_validation_error(page, "Trip dates")


async def _step5_passport_data(page: Page):
    """Step 5: Passport and personal data.
    NOTE: field names 'сitizenship' and 'homeсitizenship' contain
    CYRILLIC 'с' (U+0441), not Latin 'c'."""
    logger.info("Step 5: Passport data")

    await _fill_field(page, form_data.FIELD_CITIZENSHIP, form_data.CITIZENSHIP_RUSSIA)
    await _fill_field(page, "rulname", config.APPLICANT_RULNAME)
    await _fill_field(page, "rufname", config.APPLICANT_RUFNAME)
    await _fill_field(page, "birthdate", config.APPLICANT_BIRTHDATE)
    await _fill_field(page, "gender", config.APPLICANT_GENDER)
    await _fill_field(page, "doctype", form_data.DOCTYPE_ORDINARY)
    await _fill_field(page, "rupassnum", config.APPLICANT_PASSNUM)
    await _fill_field(page, "lname", config.APPLICANT_LNAME)
    await _fill_field(page, "fname", config.APPLICANT_FNAME)
    await _fill_field(page, "passdate", config.APPLICANT_PASSDATE)
    await _fill_field(page, "passtill", config.APPLICANT_PASSTILL)
    await _fill_field(page, "passwhere", form_data.CITIZENSHIP_RUSSIA)
    await _fill_field(page, form_data.FIELD_HOME_CITIZENSHIP, form_data.CITIZENSHIP_RUSSIA)
    await _fill_field(page, "homecity", config.APPLICANT_CITY)
    await _fill_field(page, "homeaddress", config.APPLICANT_ADDRESS)
    await _fill_field(page, "homepostal", config.APPLICANT_POSTAL)
    await _fill_field(page, "appemail", config.APPLICANT_EMAIL)
    await _fill_field(page, "appphone", config.APPLICANT_PHONE)

    # Fill any remaining required fields we might have missed
    await _fill_required_fields_dynamically(page)

    await _click_next(page)
    await _check_validation_error(page, "Passport data")


async def _step6_additional_substeps(page: Page):
    """Steps 6..N: Additional data, Trip details, Accommodation, Expenses.
    These vary, so we iterate: fill required fields and submit until we
    reach the calendar step."""
    substep = 0
    max_substeps = 10  # safety limit

    while substep < max_substeps:
        substep += 1
        page_text = await page.content()

        # Check if we've reached the calendar / appointment step
        if _is_calendar_page(page_text):
            logger.info("Reached calendar page after %d additional substep(s)", substep - 1)
            return

        logger.info("Step 6 substep %d: filling required fields", substep)
        await _fill_required_fields_dynamically(page)
        await _click_next(page)
        await _check_validation_error(page, f"Additional substep {substep}")

    raise RuntimeError("Exceeded max substeps without reaching calendar")


def _is_calendar_page(html: str) -> bool:
    """Detect whether we've arrived at the appointment calendar page.
    jQuery UI Datepicker creates a div.ui-datepicker or the page contains
    a characteristic heading."""
    markers = [
        "ui-datepicker",
        "choice of the appointment",
        "выбор даты",
        "appointment date",
        "datepicker",
        "hasDatepicker",
    ]
    html_lower = html.lower()
    return any(m in html_lower for m in markers)


# ---------------------------------------------------------------------------
# Calendar parsing
# ---------------------------------------------------------------------------

async def _extract_available_dates(page: Page) -> list[str]:
    """Extract available (clickable) dates from the jQuery UI Datepicker.

    In jQuery UI Datepicker:
    - Available dates are <td> with <a> inside (clickable)
    - Unavailable dates are <td class="ui-datepicker-unselectable ui-state-disabled">
    - Current month/year is shown in the header

    We also handle a simpler table-based calendar where available slots
    are <td> elements without 'disabled'/'unavailable' classes.
    """
    dates: list[str] = []

    # Try jQuery UI Datepicker first
    datepicker_present = await page.locator(".ui-datepicker").count() > 0

    if datepicker_present:
        # Get all months visible in the datepicker(s)
        dates = await page.evaluate("""() => {
            const results = [];
            const pickers = document.querySelectorAll('.ui-datepicker');
            for (const picker of pickers) {
                const monthYearEl = picker.querySelector('.ui-datepicker-title');
                if (!monthYearEl) continue;
                const monthText = monthYearEl.querySelector('.ui-datepicker-month')?.textContent || '';
                const yearText = monthYearEl.querySelector('.ui-datepicker-year')?.textContent || '';

                // Map month name to number
                const monthNames = {
                    'January': '01', 'February': '02', 'March': '03',
                    'April': '04', 'May': '05', 'June': '06',
                    'July': '07', 'August': '08', 'September': '09',
                    'October': '10', 'November': '11', 'December': '12',
                    // Russian
                    'Январь': '01', 'Февраль': '02', 'Март': '03',
                    'Апрель': '04', 'Май': '05', 'Июнь': '06',
                    'Июль': '07', 'Август': '08', 'Сентябрь': '09',
                    'Октябрь': '10', 'Ноябрь': '11', 'Декабрь': '12'
                };

                const month = monthNames[monthText.trim()] || '01';
                const year = yearText.trim();

                // Available days have an <a> tag inside <td>
                const availableDays = picker.querySelectorAll(
                    'td[data-handler="selectDay"] a'
                );
                for (const dayEl of availableDays) {
                    const day = dayEl.textContent.trim().padStart(2, '0');
                    results.push(day + '.' + month + '.' + year);
                }
            }
            return results;
        }""")
    else:
        # Fallback: look for a table-based calendar
        dates = await page.evaluate("""() => {
            const results = [];
            // Look for calendar table cells that are clickable / not disabled
            const cells = document.querySelectorAll(
                'table.calendar td:not(.disabled):not(.unavailable):not(.ui-state-disabled)'
            );
            for (const cell of cells) {
                const link = cell.querySelector('a');
                if (link) {
                    const text = link.getAttribute('data-date') ||
                                 link.getAttribute('title') ||
                                 link.textContent.trim();
                    if (text) results.push(text);
                }
            }
            return results;
        }""")

    # Also try to pick up dates from any custom slot display
    if not dates:
        dates = await page.evaluate("""() => {
            const results = [];
            // Some implementations show available slots as links or buttons
            const slots = document.querySelectorAll(
                '.slot-available, .date-available, a.available, [data-available="true"]'
            );
            for (const slot of slots) {
                const text = slot.getAttribute('data-date') ||
                             slot.textContent.trim();
                if (text) results.push(text);
            }
            return results;
        }""")

    logger.info("Found %d available date(s)", len(dates))
    return dates


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

async def check_slots() -> list[str]:
    """Navigate the italyvms.com form through all steps and return
    a list of available appointment dates (as 'dd.mm.yyyy' strings).

    Raises:
        ConnectionError: if the site is unreachable
        RuntimeError: if a form step fails validation
        TimeoutError: if a step exceeds the timeout
    """
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        context = await browser.new_context(
            locale="en-US",
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
        )
        page = await context.new_page()

        try:
            # Navigate to the form entry point
            logger.info("Opening italyvms.com form...")
            try:
                await page.goto(
                    f"{form_data.BASE_URL}?lang=en",
                    wait_until="networkidle",
                    timeout=STEP_TIMEOUT,
                )
            except PlaywrightTimeout:
                raise ConnectionError("italyvms.com is unreachable or too slow")

            # Give fingerprint2.js time to compute the browser fingerprint
            await page.wait_for_timeout(2000)

            # Walk through all form steps
            await _step1_beginning(page)
            await _step2_processing_time(page)
            await _step3_center_notice(page)
            await _step4_trip_dates(page)
            await _step5_passport_data(page)
            await _step6_additional_substeps(page)

            # We should now be on the calendar page
            available = await _extract_available_dates(page)
            return available

        except PlaywrightTimeout as exc:
            logger.error("Timeout during form navigation: %s", exc)
            try:
                await page.screenshot(path="/tmp/vms_timeout_debug.png")
                logger.info("Debug screenshot saved to /tmp/vms_timeout_debug.png")
            except Exception:
                pass
            raise TimeoutError(str(exc)) from exc  # built-in TimeoutError

        except ConnectionError:
            raise

        except Exception as exc:
            logger.error("Error during form navigation: %s", exc)
            try:
                await page.screenshot(path="/tmp/vms_error_debug.png")
                logger.info("Debug screenshot saved to /tmp/vms_error_debug.png")
            except Exception:
                pass
            raise

        finally:
            await browser.close()
