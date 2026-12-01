# Requirements

## User Story

**TICKET:** SUP-1
**TITLE:** Book a Hotel Room as a Guest User
**DESCRIPTION:** As a guest user, I want to search available hotel rooms, view room details, and make a room reservation without creating an account, so that I can easily book accommodation for my stay.

**Business Requirement:** The application should allow users to browse hotels, select available rooms, provide booking details, and receive booking confirmation without requiring user authentication or online payment processing.

---

## Clarifications (Q&A Summary)

Based on consultation with stakeholders, the following decisions were made:

| Question | Decision |
|----------|----------|
| **Data Source** | Mock/static hotel data (hardcoded, no external API or database) |
| **Search Filters** | Only 4 basic criteria: Destination, Check-in Date, Check-out Date, Number of Guests |
| **Room Availability** | Show Available/Unavailable status (no occupancy percentage) |
| **Guest Information** | Full Name, Email, Mobile (phone validation required), Address (required), Special Requests (optional) |
| **Booking Storage** | Browser session storage (client-side only, no backend persistence) |
| **Booking Confirmation** | Display on-screen confirmation + generate PDF receipt client-side |
| **Session Persistence** | Session data persists until browser close |
| **Error Handling** | Prevent double-submit; graceful network error handling |
| **UI/UX** | Interactive web application, mobile-responsive, WCAG 2.1 Level A accessibility |
| **Browser Compatibility** | Chrome, Firefox, Safari, Edge (modern versions) |
| **Performance Targets** | Search results within 2 seconds; standard web app SLAs |
| **Data Retention** | No backend data retention; session-only persistence |

---

## Functional Requirements

### FR1: Hotel Search
- User can search hotels by:
  - **Destination/Location** (text input, e.g., "New York", "Mumbai")
  - **Check-in Date** (date picker, cannot be in the past)
  - **Check-out Date** (date picker, must be after check-in date)
  - **Number of Guests** (numeric input, minimum 1, maximum typically 10)
- System filters mock hotel database and displays matching hotels with available rooms
- Search results display hotel name, location, and list of available rooms for the selected dates
- If no results match, display "No hotels found for your search criteria" message

### FR2: View Hotel and Room Details
- User can click on a hotel to view:
  - **Hotel Information:** Name, Location/Address, Star Rating (optional visual indicator)
  - **Room Information (for each room):**
    - Room Type (e.g., Single, Double, Suite)
    - Room Capacity (number of guests it can accommodate)
    - Room Amenities (list, e.g., WiFi, Air Conditioning, TV, Bathroom)
    - Price per Night (numeric value)
    - Availability Status (Available/Unavailable)
    - Room Images (optional placeholder or mock image URL)

### FR3: Select Room
- User can select an available room from the hotel's room list
- System prevents selection of unavailable rooms (button disabled or hidden)
- Selected room is highlighted or indicated on the UI
- User can change their selection before proceeding to booking information

### FR4: Enter Guest Information
- User provides booking details:
  - **Full Name** (required, text input, min 3 characters)
  - **Email Address** (required, text input, valid email format)
  - **Mobile Number** (required, numeric/phone input, valid phone format; e.g., 10 digits for India, international support optional)
  - **Address** (required, text input, min 10 characters)
  - **Special Requests** (optional, text area, no character limit enforced)
- System validates all required fields before proceeding
- Error messages displayed for invalid inputs (e.g., "Please enter a valid email")

### FR5: Review Booking Summary
- System displays a confirmation screen with:
  - **Hotel Details:** Hotel name, location
  - **Room Details:** Room type, capacity, amenities, price per night
  - **Stay Duration:** Check-in date, check-out date, number of nights
  - **Guest Details:** Full Name, Email, Mobile, Address
  - **Total Cost Calculation:** (Price per Night × Number of Nights) displayed clearly
- User can review all details before final confirmation
- User can go back to edit guest information if needed

### FR6: Confirm Booking
- User clicks "Confirm Booking" button
- System generates a unique Booking ID (format: BOK-YYYYMMDD-XXXXX, where XXXXX is a random 5-digit alphanumeric)
- Booking is recorded in browser session storage with timestamp
- System displays confirmation page immediately

### FR7: Booking Confirmation Display
- Confirmation page displays:
  - **Booking ID** (prominently displayed)
  - **Hotel Name and Location**
  - **Room Details** (type, capacity, amenities, price)
  - **Guest Details** (name, email, phone, address)
  - **Stay Duration** (check-in date, check-out date, number of nights)
  - **Total Amount Payable** (displayed but noted as "Not Charged")
  - **Confirmation Timestamp**
- Confirmation message: "Your booking is confirmed. A reference booking ID [BOK-XXXXX] has been generated."

### FR8: PDF Receipt Generation
- System provides a "Download Receipt" button on the confirmation page
- Clicking the button generates a PDF receipt containing:
  - All confirmation details (Hotel, Room, Guest, Booking ID, Stay Duration, Total Cost)
  - Professional formatting with logo placeholder (if applicable)
  - Generated timestamp
- PDF downloads to user's default Downloads folder

### FR9: No Login Required
- Entire booking flow accessible without user registration or login
- No authentication barriers at any stage
- No "Create Account" prompts or mandatory login screens

### FR10: No Payment Processing
- No payment gateway integration (Stripe, PayPal, etc.)
- No payment card entry fields
- Booking confirmation does not deduct any payment
- Total cost displayed for reference only ("Not Charged" clearly noted)
- No refund, payment failure, or transaction-related screens

---

## Non-Functional Requirements

### NFR1: Security
- No sensitive payment information collected or transmitted
- Session data not persisted to backend (client-side session storage only)
- No API keys, credentials, or secrets exposed in frontend code
- Input validation to prevent injection attacks (XSS protection)
- HTTPS recommended for deployment (not enforced for local development)

### NFR2: Performance
- Hotel search results displayed within **2 seconds**
- Page load time < 3 seconds on standard internet connection (3G/4G)
- Smooth UI interactions (60 FPS target on modern browsers)
- Mock data should be lightweight (< 1MB total)

### NFR3: Scalability & Browser Support
- Support for modern browsers: Chrome (latest 2 versions), Firefox (latest 2 versions), Safari (latest 2 versions), Edge (latest 2 versions)
- Responsive design: Desktop (1920x1080), Tablet (768x1024), Mobile (375x667)
- Mobile-first approach recommended

### NFR4: Accessibility (WCAG 2.1 Level A)
- All form inputs labeled with descriptive text
- Keyboard navigation support (Tab, Enter, Escape)
- Screen reader compatibility (semantic HTML, ARIA labels where needed)
- Color contrast ratio >= 4.5:1 for text (Level AA standard)
- Error messages associated with form fields
- Skip navigation links for keyboard users

### NFR5: Error Handling & Resilience
- Graceful error messages for all error conditions (e.g., "Please fill all required fields")
- Form validation errors shown in-line with field focus
- Double-submit protection: "Confirm Booking" button disabled after first click until confirmation completes
- Timeout handling: If a session expires (> 30 minutes idle), warn user before data is cleared
- Browser back-button handling: Warn user if going back from confirmation page ("Are you sure?")

### NFR6: Data Handling
- **Session Storage:** Store booking data and Booking ID in the browser session (mechanism decided in Architecture stage)
- **Data Lifetime:** Session data cleared when browser is closed
- **Local Data:** No persistent backend database; all data ephemeral
- **Privacy:** No tracking, analytics, or cookies (beyond session management)
- **User Data:** Booking information retained only during session; no GDPR or data retention obligations

### NFR7: Maintainability & Code Quality
- Code follows consistent formatting and naming conventions
- Modular structure (routes, templates, mock data, validation, PDF generation in separate modules)
- Clear separation of concerns: UI, logic, data handling
- Inline comments for complex logic
- README with setup and usage instructions

### NFR8: Testing & Verification
- Application verified with **Playwright** E2E tests covering all acceptance criteria
- Unit tests for validation logic (email, phone format, date range)
- Integration tests for complete booking flow (search → select → confirm)
- No hardcoded secrets in test fixtures

---

## Acceptance Criteria

### AC1: Search Hotels
- [ ] User can search using Destination, Check-in Date, Check-out Date, Number of Guests
- [ ] System displays matching hotels with available rooms
- [ ] "No hotels found" message shown when search yields no results
- [ ] Search results update instantly (< 2 seconds)

### AC2: View Hotel and Room Details
- [ ] Hotel name, location, and star rating visible
- [ ] Room type, capacity, amenities, price, availability status displayed for each room
- [ ] Room images (placeholder or mock) shown if applicable

### AC3: Select Room
- [ ] User can click/select an available room
- [ ] Unavailable rooms are non-selectable (button disabled/greyed out)
- [ ] Selected room is highlighted or visually indicated
- [ ] User can change selection before proceeding

### AC4: Enter Guest Information
- [ ] Full Name field (required, min 3 characters)
- [ ] Email Address field (required, valid format)
- [ ] Mobile Number field (required, valid phone format with format validation)
- [ ] Address field (required, min 10 characters)
- [ ] Special Requests field (optional, no length limit)
- [ ] Validation errors displayed for invalid inputs
- [ ] Form cannot be submitted with missing required fields

### AC5: Review Booking Summary
- [ ] Booking summary page displays all hotel, room, guest, and cost details
- [ ] User can review and edit guest information before confirmation
- [ ] Total cost calculated correctly (Price per Night × Number of Nights)

### AC6: Confirm Booking
- [ ] "Confirm Booking" button generates unique Booking ID (format: BOK-YYYYMMDD-XXXXX)
- [ ] Booking stored in browser session storage
- [ ] Confirmation page displayed immediately after confirmation
- [ ] No duplicate bookings if user clicks button twice (double-submit protection)

### AC7: Booking Confirmation Display
- [ ] Booking ID, hotel details, room details, guest details, stay duration displayed on confirmation page
- [ ] Confirmation message shown: "Your booking is confirmed. Reference: [BOK-XXXXX]"
- [ ] Confirmation timestamp visible

### AC8: PDF Receipt Generation
- [ ] "Download Receipt" button available on confirmation page
- [ ] PDF receipt contains all booking details (hotel, room, guest, booking ID, dates, cost)
- [ ] PDF downloads successfully to user's machine

### AC9: No Login Required
- [ ] Entire flow accessible without registration or login
- [ ] No authentication prompts or barriers
- [ ] No "Sign Up" or "Log In" screens

### AC10: No Payment Processing
- [ ] No payment gateway screens or card entry fields
- [ ] Total cost displayed for information only
- [ ] "Not Charged" or similar note clearly visible
- [ ] Booking confirmed without payment

---

## Data Requirements

### Mock Hotel Database Schema

#### Hotel Object
```
{
  hotelId: string (unique identifier, e.g., "H001")
  name: string (e.g., "Grand Palace Hotel")
  location: string (e.g., "Mumbai, India")
  starRating: number (1-5)
  address: string (full address)
  rooms: Room[] (array of Room objects)
}
```

#### Room Object
```
{
  roomId: string (unique identifier, e.g., "H001-R001")
  hotelId: string (reference to parent hotel)
  type: string (enum: "Single", "Double", "Suite", "Deluxe")
  capacity: number (number of guests)
  amenities: string[] (array, e.g., ["WiFi", "AC", "TV", "Bathroom"])
  pricePerNight: number (in currency, e.g., 5000)
  imageUrl: string (optional, placeholder URL)
  availableDates: DateRange[] (array of available date ranges)
}
```

#### Booking Object (Session Storage)
```
{
  bookingId: string (unique, e.g., "BOK-20261201-A1B2C")
  hotelId: string
  roomId: string
  checkInDate: string (ISO format: YYYY-MM-DD)
  checkOutDate: string (ISO format: YYYY-MM-DD)
  numberOfNights: number
  numberOfGuests: number
  guestName: string
  guestEmail: string
  guestPhone: string
  guestAddress: string
  specialRequests: string (optional)
  roomPrice: number
  totalCost: number (price × nights)
  timestamp: string (ISO timestamp when booking confirmed)
}
```

### Validation Rules

| Field | Validation |
|-------|-----------|
| Full Name | Min 3 characters, max 100 characters, alphabets + spaces allowed |
| Email | Valid email format (RFC 5322 simplified) |
| Phone | 10-digit format for India; international formats optional |
| Address | Min 10 characters, max 500 characters |
| Check-in Date | Cannot be in the past, must be before Check-out Date |
| Check-out Date | Must be after Check-in Date, minimum 1 night stay |
| Number of Guests | Min 1, max room capacity |
| Special Requests | Optional, max 500 characters |

---

## User Flows

### Flow 1: Hotel Search
1. User lands on application home page
2. User enters: Destination, Check-in Date, Check-out Date, Number of Guests
3. User clicks "Search" button
4. System queries mock hotel database, filters by dates and location
5. System displays matching hotels with available rooms
6. User selects a hotel to view details

### Flow 2: Room Selection & Booking Details
1. User views hotel and room details
2. User selects an available room
3. System highlights selected room
4. User clicks "Continue" or "Book This Room"
5. User is taken to Guest Information form
6. User enters: Name, Email, Phone, Address, Special Requests (optional)
7. User clicks "Review Booking"

### Flow 3: Booking Confirmation & Receipt
1. User reviews booking summary (hotel, room, stay dates, guest info, total cost)
2. User can edit guest info (back button) or confirm
3. User clicks "Confirm Booking"
4. System generates Booking ID, stores in session storage
5. System displays confirmation page with all details
6. User can click "Download Receipt" to generate and download PDF
7. User can click "New Search" to start another search

---

## Assumptions & Constraints

### Assumptions
- **No Backend Functionality:** A minimal Python web app serves pages and mock data only; no database, external API, authentication, or server-side booking storage
- **Mock Data:** Hotel and room data is hardcoded/static; no real-time inventory management
- **Session-Based Persistence:** Booking data stored in browser session storage; lost when browser closes
- **Single User Session:** Each browser tab/window is independent; no cross-tab sync
- **Standard Internet:** Assumes stable internet connection (no offline mode)
- **Modern Browsers:** Assumes current versions of Chrome, Firefox, Safari, Edge
- **User Devices:** Desktop, tablet, mobile devices with standard screen sizes

### Constraints
- **No Backend Services:** No database, no API server, no authentication
- **No Payment:** No real payment processing, no payment gateways
- **No User Accounts:** No registration, no login, no user profiles
- **No Real-Time Updates:** Room availability is static; not updated based on other users
- **No Email/SMS Notifications:** Confirmation only shown on screen; no email or SMS delivery
- **No Booking History:** Booking data not persisted; lost when session ends
- **No Admin Features:** No admin panel to manage hotels, rooms, or bookings
- **No Multi-Language Support:** English only (unless specified otherwise)

---

## Out of Scope

The following are explicitly out of scope and will not be implemented:

- User Registration and Account Management
- User Login/Logout
- Password Reset and Security
- Online Payment Processing (Stripe, PayPal, etc.)
- Payment Refund Processing
- Booking Cancellation and Modification
- Booking History and Previous Reservations
- Loyalty Programs and Rewards
- Multi-Language Support (non-English)
- Real-Time Room Availability Sync
- Email/SMS Notifications
- Admin Panel for Hotel/Room Management
- Multi-Property Hotel Chain Support
- Advanced Filtering (Price Range, Star Rating, Amenity-Based)
- Room Upgrade or Upselling
- Travel Insurance
- Currency Conversion
- Tax Calculation and Invoice
- Booking Deposits or Pre-Payments
- API Integration with Third-Party Systems

---

## Open Questions

None. All clarifications have been captured and decisions documented above.

---

## Delivery Notes

### Technology Stack (Python Web Application, No Persistence Backend)
- **Framework:** Lightweight Python web framework (e.g., Flask or FastAPI; final choice in Architecture stage) serving server-rendered, interactive pages
- **Data:** Hardcoded mock hotel/room data in Python modules; no database or external API
- **Booking State:** Browser session (server-signed session cookie or `sessionStorage`; final choice in Architecture stage); nothing persisted server-side
- **PDF Generation:** Python PDF library (e.g., ReportLab or fpdf2) or client-side library (final choice in Architecture stage)
- **Date Picker:** Standard HTML5 `<input type="date">`
- **Testing:** Playwright (via Playwright MCP) for E2E tests, pytest for unit/integration tests

### Development Environment
- Python 3.10+ with `venv` and `pip`
- Linter and formatter (e.g., Ruff, Black)
- Testing frameworks (pytest, Playwright)

### Deployment
- Runs locally as a single Python web process
- No database, authentication, or payment infrastructure required
- HTTPS strongly recommended for production

---

## Approval

**Requirements Status:** Ready for Architecture Stage (Stage 2)
**Date Captured:** December 1, 2026
**Reviewed By:** Requirements Agent
**Awaiting:** Human Approval before Stage 2 (Architecture)
