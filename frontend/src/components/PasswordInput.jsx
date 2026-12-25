import { useState } from "react";
import Input from "./Input";
// Password box with a Show / Hide button. Show only reveals what is typed in the box now;
// a saved password never comes back from the server, so an empty box has no button.

function PasswordInput(props) {
    const [visible, setVisible] = useState(false)
  return (
    <div className="relative">
        <Input {...props} type={visible ? 'text': 'password'} className="pr-16"/>
        {props.value && <button
        type="button"
        onClick={() => setVisible((v) => !v)}
        className="absolute right-2 top-1/2 -translate-y-1/2 rounded px-1.5 py-1 text-[12.5px] font-semibold text-link"
        aria-label= {visible ? 'Hide password' : 'Show Password'}
        >
            {visible ? 'Hide': 'Show'}
        </button>}
    </div>
  )
}

export default PasswordInput