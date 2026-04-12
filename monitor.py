"""Playwright-based monitor: navigates the italyvms.com multi-step form
and extracts available appointment dates from the calendar."""

import logging
from playwright.async_api import async_playwright, Page
from playwright.async_api import TimeoutError as PlaywrightTimeout

import form_data

logger = logging.getLogger(__name__)

STEP_TIMEOUT = 30_000  # ms


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _fill_field(page: Page, name: str, value: str):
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
    # Try multiple selectors — the site may use various button types
    selectors = [
        'input[type="submit"]',
        'button[type="submit"]',
        'input[type="button"][value*="Next"]',
        'input[type="button"][value*="next"]',
        'button:has-text("Next")',
        'a:has-text("Next")',
        'input[value="Next"]',
        'input[value="next"]',
        'input[value="NEXT"]',
        '.next-btn',
        '.btn-next',
        '#next',
        'button:has-text("Далее")',
        'input[value="Далее"]',
    ]
    for sel in selectors:
        loc = page.locator(sel).last
        if await loc.count() > 0 and await loc.is_visible():
            await loc.click()
            await page.wait_for_load_state("networkidle", timeout=STEP_TIMEOUT)
            return

    # Fallback: click any visible button/input that looks like a submit
    fallback = page.locator(
        'button, input[type="button"], input[type="submit"]'
    ).last
    await fallback.wait_for(state="visible", timeout=STEP_TIMEOUT)
    await fallback.click()
    await page.wait_for_load_state("networkidle", timeout=STEP_TIMEOUT)


async def _check_validation_error(page: Page, step_name: str):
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
    required = page.locator('[check="z"]')
    count = await required.count()
    for i in range(count):
        el = required.nth(i)
        name = await el.get_attribute("name")
        if not name:
            continue

        tag = await el.evaluate("el => el.tagName.toLowerCase()")
        input_type = (await el.get_attribute("type") or "text").lower()

        if tag == "select":
            current = await el.evaluate("el => el.value")
            if current and current != "" and current != "0":
                continue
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
# Step handlers (accept session dict with user data)
# ---------------------------------------------------------------------------

async def _log_page_info(page: Page, step: str):
    """Log current page title and URL for debugging."""
    title = await page.title()
    url = page.url
    logger.info("  [%s] URL=%s title=%s", step, url, title)


async def _step1_beginning(page: Page, session: dict):
    logger.info("Step 1: Beginning")
    await _log_page_info(page, "step1")
    visa_code = form_data.VISA_TYPES.get(session["visa_type"], "13")

    await _fill_field(page, "center", form_data.CENTER_MOSCOW)
    await _fill_field(page, "vtype", visa_code)
    await _fill_field(page, "num_of_person", str(session["num_persons"]))
    await _fill_field(page, "email", session["email"])
    await _fill_field(page, "pers_info", "1")
    await _fill_field(page, "mobil_info", "1")
    await _click_next(page)
    await _check_validation_error(page, "Beginning")


async def _try_fill_field(page: Page, name: str, value: str) -> bool:
    """Try to fill a field, return False if it doesn't exist."""
    loc = page.locator(f'[name="{name}"]')
    if await loc.count() == 0:
        logger.debug("Field '%s' not found, skipping", name)
        return False
    await _fill_field(page, name, value)
    return True


async def _step_accept_and_next(page: Page, field_name: str, step_label: str):
    """Try to accept a checkbox/field and click Next. Skip if field missing."""
    logger.info("Step: %s", step_label)
    found = await _try_fill_field(page, field_name, "1")
    if found:
        await _click_next(page)
        await _check_validation_error(page, step_label)
    else:
        logger.info("  Skipping '%s' — field '%s' not on page", step_label, field_name)


async def _step4_trip_dates(page: Page, session: dict):
    logger.info("Step 4: Trip dates")
    await _fill_field(page, "s_date", session["trip_start"])
    await _fill_field(page, "f_date", session["trip_end"])
    await _click_next(page)
    await _check_validation_error(page, "Trip dates")


async def _step5_passport_data(page: Page, applicant: dict, session: dict):
    """Step 5: Passport and personal data.
    NOTE: field names contain CYRILLIC 'с' (U+0441)."""
    logger.info("Step 5: Passport data")

    citizenship = applicant.get("citizenship", form_data.CITIZENSHIP_RUSSIA)

    await _fill_field(page, form_data.FIELD_CITIZENSHIP, citizenship)
    await _fill_field(page, "rulname", applicant.get("rulname", applicant.get("lname", "")))
    await _fill_field(page, "rufname", applicant.get("rufname", applicant.get("fname", "")))
    await _fill_field(page, "birthdate", applicant.get("birthdate", ""))
    await _fill_field(page, "gender", str(applicant.get("gender", "1")))
    await _fill_field(page, "doctype", form_data.DOCTYPE_ORDINARY)
    await _fill_field(page, "rupassnum", applicant.get("passnum", ""))
    await _fill_field(page, "lname", applicant.get("lname", ""))
    await _fill_field(page, "fname", applicant.get("fname", ""))
    await _fill_field(page, "passdate", applicant.get("passdate", ""))
    await _fill_field(page, "passtill", applicant.get("passtill", ""))
    await _fill_field(page, "passwhere", citizenship)
    await _fill_field(page, form_data.FIELD_HOME_CITIZENSHIP, citizenship)
    await _fill_field(page, "homecity", "Moscow")
    await _fill_field(page, "homeaddress", session.get("address", "-"))
    await _fill_field(page, "homepostal", session.get("postal", "119017"))
    await _fill_field(page, "appemail", session.get("email", ""))
    await _fill_field(page, "appphone", session.get("phone", ""))

    await _fill_required_fields_dynamically(page)
    await _click_next(page)
    await _check_validation_error(page, "Passport data")


async def _step6_additional_substeps(page: Page):
    substep = 0
    max_substeps = 10
    while substep < max_substeps:
        substep += 1
        page_text = await page.content()
        if _is_calendar_page(page_text):
            logger.info("Reached calendar after %d substep(s)", substep - 1)
            return
        logger.info("Step 6 substep %d: filling required fields", substep)
        await _fill_required_fields_dynamically(page)
        await _click_next(page)
        await _check_validation_error(page, f"Additional substep {substep}")
    raise RuntimeError("Exceeded max substeps without reaching calendar")


def _is_calendar_page(html: str) -> bool:
    markers = [
        "ui-datepicker", "choice of the appointment",
        "appointment date", "datepicker", "hasDatepicker",
    ]
    html_lower = html.lower()
    return any(m in html_lower for m in markers)


# ---------------------------------------------------------------------------
# Calendar parsing
# ---------------------------------------------------------------------------

async def _extract_available_dates(page: Page) -> list[str]:
    dates: list[str] = []
    datepicker_present = await page.locator(".ui-datepicker").count() > 0

    if datepicker_present:
        dates = await page.evaluate("""() => {
            const results = [];
            const pickers = document.querySelectorAll('.ui-datepicker');
            for (const picker of pickers) {
                const titleEl = picker.querySelector('.ui-datepicker-title');
                if (!titleEl) continue;
                const monthText = (titleEl.querySelector('.ui-datepicker-month')?.textContent || '').trim();
                const yearText = (titleEl.querySelector('.ui-datepicker-year')?.textContent || '').trim();
                const mn = {
                    'January':'01','February':'02','March':'03','April':'04',
                    'May':'05','June':'06','July':'07','August':'08',
                    'September':'09','October':'10','November':'11','December':'12',
                    'Январь':'01','Февраль':'02','Март':'03','Апрель':'04',
                    'Май':'05','Июнь':'06','Июль':'07','Август':'08',
                    'Сентябрь':'09','Октябрь':'10','Ноябрь':'11','Декабрь':'12'
                };
                const month = mn[monthText] || '01';
                for (const a of picker.querySelectorAll('td[data-handler="selectDay"] a')) {
                    results.push(a.textContent.trim().padStart(2,'0') + '.' + month + '.' + yearText);
                }
            }
            return results;
        }""")
    else:
        dates = await page.evaluate("""() => {
            const r = [];
            for (const c of document.querySelectorAll(
                'table.calendar td:not(.disabled):not(.unavailable):not(.ui-state-disabled)'
            )) {
                const a = c.querySelector('a');
                if (a) r.push(a.getAttribute('data-date') || a.getAttribute('title') || a.textContent.trim());
            }
            return r.filter(Boolean);
        }""")

    if not dates:
        dates = await page.evaluate("""() => {
            const r = [];
            for (const s of document.querySelectorAll(
                '.slot-available, .date-available, a.available, [data-available="true"]'
            )) r.push(s.getAttribute('data-date') || s.textContent.trim());
            return r.filter(Boolean);
        }""")

    logger.info("Found %d available date(s)", len(dates))
    return dates


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

async def check_slots(session: dict) -> list[str]:
    """Navigate the form using session data and return available dates.

    Args:
        session: dict with visa_type, num_persons, trip_start, trip_end,
                 email, phone, address, postal, applicants[].
    """
    applicant = session["applicants"][0]

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        ctx = await browser.new_context(
            locale="en-US",
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
        )
        page = await ctx.new_page()

        try:
            logger.info("Opening italyvms.com form...")
            try:
                await page.goto(
                    f"{form_data.BASE_URL}?lang=en",
                    wait_until="networkidle",
                    timeout=STEP_TIMEOUT,
                )
            except PlaywrightTimeout:
                raise ConnectionError("italyvms.com is unreachable or too slow")

            await page.wait_for_timeout(2000)

            await _step1_beginning(page, session)
            await _step_accept_and_next(page, "process_accept", "Processing time notice")
            await _step_accept_and_next(page, "center_accept", "Center notice")
            await _step4_trip_dates(page, session)
            await _step5_passport_data(page, applicant, session)
            await _step6_additional_substeps(page)

            return await _extract_available_dates(page)

        except PlaywrightTimeout as exc:
            logger.error("Timeout: %s", exc)
            try:
                await page.screenshot(path="/tmp/vms_timeout_debug.png")
            except Exception:
                pass
            raise TimeoutError(str(exc)) from exc

        except ConnectionError:
            raise

        except Exception as exc:
            logger.error("Error: %s", exc)
            try:
                await page.screenshot(path="/tmp/vms_error_debug.png")
            except Exception:
                pass
            raise

        finally:
            await browser.close()
